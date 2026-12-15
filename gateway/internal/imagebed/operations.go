package imagebed

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// DefaultOpsTimeout bounds the operational image-bed requests (usage, delete).
// Cleanup gets an extra 30s because PHP may remove many files; this mirrors
// ImagebedClient.cleanup()'s timeout + 30s in Python.
const (
	DefaultOpsTimeout  = 60 * time.Second
	CleanupExtraBudget = 30 * time.Second
)

// UsageDay is one entry of the PHP stats by_day array.
type UsageDay struct {
	Date  string `json:"date"`
	Count int64  `json:"count"`
	Bytes int64  `json:"bytes"`
}

// UsageResult mirrors services.image_storage_service._normalize_imagebed_usage:
// the normalized shape returned by imagebed_usage() on the Python side.
type UsageResult struct {
	Images     int64      `json:"images"`
	Thumbs     int64      `json:"thumbs"`
	TotalFiles int64      `json:"total_files"`
	TotalBytes int64      `json:"total_bytes"`
	TotalMB    float64    `json:"total_mb"`
	OldestAt   *string    `json:"oldest_at"`
	NewestAt   *string    `json:"newest_at"`
	ByDay      []UsageDay `json:"by_day"`
}

// CleanupResult mirrors the normalized return value of
// image_storage_service.imagebed_cleanup(): removed/freed_mb plus the
// normalized usage snapshot when PHP returned "after".
type CleanupResult struct {
	Removed int64        `json:"removed"`
	FreedMB float64      `json:"freed_mb"`
	After   *UsageResult `json:"after"`
}

// DeleteResult is the normalized delete payload. PHP normally returns
// {"deleted": true}; id/path are echoed when PHP included them so Python gets
// the same information as a direct ImagebedClient.delete() call.
type DeleteResult struct {
	Deleted bool   `json:"deleted"`
	ID      string `json:"id,omitempty"`
	Path    string `json:"path,omitempty"`
}

// Stats calls GET {base}{api}?action=stats with X-Api-Token and returns the
// normalized usage snapshot.
func (c *Client) Stats(ctx context.Context, baseURL, apiPath, token string) (*UsageResult, error) {
	target, err := NormalizeTarget(baseURL, apiPath, token, "")
	if err != nil {
		return nil, err
	}
	endpoint := target.BaseURL + target.APIPath + "?action=stats"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, &Error{Kind: KindInvalid, Message: "build imagebed stats request: " + err.Error(), Err: err}
	}
	setImagebedHeaders(req, target.Token, "")
	resp, err := c.httpClient().Do(req)
	if err != nil {
		return nil, classifyTransportError("imagebed stats", err)
	}
	defer resp.Body.Close()
	data, parseErr := c.readEnvelope(resp)
	if parseErr != nil {
		return nil, parseErr
	}
	return normalizeUsageData(data), nil
}

// Cleanup calls POST {base}{api}?action=cleanup with the same form fields as
// ImagebedClient.cleanup() and returns the normalized cleanup summary.
func (c *Client) Cleanup(ctx context.Context, baseURL, apiPath, token string, maxMB, retentionHours int64) (*CleanupResult, error) {
	if maxMB < 0 {
		maxMB = 0
	}
	if retentionHours < 0 {
		retentionHours = 0
	}
	form := url.Values{}
	form.Set("max_mb", strconv.FormatInt(maxMB, 10))
	form.Set("retention_hours", strconv.FormatInt(retentionHours, 10))
	data, err := c.postImagebedForm(ctx, "cleanup", baseURL, apiPath, token, form)
	if err != nil {
		return nil, err
	}
	return normalizeCleanupData(data), nil
}

// Delete calls POST {base}{api}?action=delete with id and/or path and returns
// the normalized result.  At least one target is required (same contract as
// ImagebedClient.delete()).
func (c *Client) Delete(ctx context.Context, baseURL, apiPath, token, id, path string) (*DeleteResult, error) {
	targetID := strings.TrimSpace(id)
	targetPath := strings.TrimSpace(path)
	if targetID == "" && targetPath == "" {
		return nil, fmt.Errorf("%w: delete requires id or path", ErrInvalidRequest)
	}
	form := url.Values{}
	if targetID != "" {
		form.Set("id", targetID)
	}
	if targetPath != "" {
		form.Set("path", targetPath)
	}
	data, err := c.postImagebedForm(ctx, "delete", baseURL, apiPath, token, form)
	if err != nil {
		return nil, err
	}
	return normalizeDeleteData(data), nil
}

// postImagebedForm sends one urlencoded POST (cleanup/delete) and returns the
// parsed envelope data map.  Operational calls are single-attempt by design:
// the caller (Python) falls back to the direct PHP client on any failure.
func (c *Client) postImagebedForm(ctx context.Context, action, baseURL, apiPath, token string, form url.Values) (map[string]any, error) {
	target, err := NormalizeTarget(baseURL, apiPath, token, "")
	if err != nil {
		return nil, err
	}
	endpoint := target.BaseURL + target.APIPath + "?action=" + url.QueryEscape(action)
	body := form.Encode()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, strings.NewReader(body))
	if err != nil {
		return nil, &Error{Kind: KindInvalid, Message: "build imagebed " + action + " request: " + err.Error(), Err: err}
	}
	setImagebedHeaders(req, target.Token, "application/x-www-form-urlencoded; charset=utf-8")
	resp, err := c.httpClient().Do(req)
	if err != nil {
		return nil, classifyTransportError("imagebed "+action, err)
	}
	defer resp.Body.Close()
	data, parseErr := c.readEnvelope(resp)
	if parseErr != nil {
		return nil, parseErr
	}
	return data, nil
}

func setImagebedHeaders(req *http.Request, token, contentType string) {
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", UserAgent)
	if token != "" {
		req.Header.Set("X-Api-Token", token)
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
}

func normalizeUsageData(data map[string]any) *UsageResult {
	result := &UsageResult{
		Images:     jsonInt(data, "images"),
		Thumbs:     jsonInt(data, "thumbs"),
		TotalFiles: jsonInt(data, "total_files"),
		TotalBytes: jsonInt(data, "total_bytes"),
		ByDay:      make([]UsageDay, 0),
	}
	if value, ok := jsonFloatValue(data["total_mb"]); ok {
		result.TotalMB = value
	} else {
		// Match _normalize_imagebed_usage: round(total_bytes / 1MiB, 2).
		result.TotalMB = round2(float64(result.TotalBytes) / (1024 * 1024))
	}
	result.OldestAt = optionalJSONString(data, "oldest_at")
	result.NewestAt = optionalJSONString(data, "newest_at")
	if rawDays, ok := data["by_day"].([]any); ok {
		for _, rawEntry := range rawDays {
			entry, ok := rawEntry.(map[string]any)
			if !ok {
				continue
			}
			result.ByDay = append(result.ByDay, UsageDay{
				Date:  jsonString(entry, "date"),
				Count: jsonInt(entry, "count"),
				Bytes: jsonInt(entry, "bytes"),
			})
		}
	}
	return result
}

func normalizeCleanupData(data map[string]any) *CleanupResult {
	result := &CleanupResult{Removed: jsonInt(data, "removed")}
	if result.Removed < 0 {
		result.Removed = 0
	}
	if value, ok := jsonFloatValue(data["freed_mb"]); ok && value > 0 {
		result.FreedMB = value
	}
	if after, ok := data["after"].(map[string]any); ok {
		result.After = normalizeUsageData(after)
	}
	return result
}

func normalizeDeleteData(data map[string]any) *DeleteResult {
	return &DeleteResult{
		Deleted: jsonBool(data, "deleted", false),
		ID:      jsonString(data, "id"),
		Path:    jsonString(data, "path"),
	}
}

func jsonFloatValue(value any) (float64, bool) {
	switch typed := value.(type) {
	case json.Number:
		parsed, err := typed.Float64()
		return parsed, err == nil
	case float64:
		return typed, true
	case int64:
		return float64(typed), true
	case string:
		trimmed := strings.TrimSpace(typed)
		if trimmed == "" {
			return 0, false
		}
		parsed, err := strconv.ParseFloat(trimmed, 64)
		return parsed, err == nil
	case bool:
		if typed {
			return 1, true
		}
		return 0, true
	default:
		return 0, false
	}
}

func optionalJSONString(data map[string]any, key string) *string {
	value := jsonString(data, key)
	if value == "" {
		return nil
	}
	return &value
}

func round2(value float64) float64 {
	// Python's round(x, 2) uses banker's rounding; RoundToEven matches it for
	// the half-way cases while ordinary values behave identically.
	return math.RoundToEven(value*100) / 100
}
