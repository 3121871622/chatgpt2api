package imagebed

import (
	"errors"
	"fmt"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
)

var (
	// ErrInvalidRequest marks a malformed caller request (400 at the API).
	ErrInvalidRequest = errors.New("invalid imagebed request")
	// ErrInvalidRel marks an unsafe or unsupported relative asset path.
	ErrInvalidRel = errors.New("invalid image rel path")
	// ErrOutsideRoot marks a path (or symlink target) outside the image root.
	ErrOutsideRoot = errors.New("image path escapes the local image root")
	// ErrNotFound marks a missing image or missing local root.
	ErrNotFound = errors.New("image file not found")
	// ErrTooLarge marks an asset above the configured byte limit.
	ErrTooLarge = errors.New("image file exceeds the size limit")
)

// allowedImageExtensions matches services.image_storage_service.IMAGE_EXTENSIONS.
var allowedImageExtensions = map[string]struct{}{
	".png":  {},
	".jpg":  {},
	".jpeg": {},
	".webp": {},
	".gif":  {},
}

// DefaultLocalRoot mirrors services.config: QINGMENG_DATA_DIR or DATA_DIR,
// defaulting to the repository-relative data dir, plus /images.  The container
// sets DATA_DIR=/data, so no new compose/.env variable is required.
func DefaultLocalRoot() string {
	if root := strings.TrimSpace(os.Getenv("IMAGEBED_LOCAL_ROOT")); root != "" {
		return root
	}
	dataDir := strings.TrimSpace(os.Getenv("QINGMENG_DATA_DIR"))
	if dataDir == "" {
		dataDir = strings.TrimSpace(os.Getenv("DATA_DIR"))
	}
	if dataDir == "" {
		dataDir = "data"
	}
	return filepath.Join(dataDir, "images")
}

// ValidateRel checks the caller-supplied asset path before it ever touches the
// filesystem.  It accepts only clean, relative, slash-separated paths with an
// image extension (matching normalize_image_relative_path in Python) and
// rejects absolute paths, drive/UNC prefixes, backslashes, '.'/'..' segments,
// ':' (Windows ADS/drive), control characters and non-image extensions.
func ValidateRel(rel string) (string, error) {
	raw := strings.TrimSpace(rel)
	if raw == "" {
		return "", fmt.Errorf("%w: rel is required", ErrInvalidRel)
	}
	if len(raw) > 512 {
		return "", fmt.Errorf("%w: rel is too long", ErrInvalidRel)
	}
	if strings.ContainsRune(raw, '\\') {
		return "", fmt.Errorf("%w: rel must use forward slashes", ErrInvalidRel)
	}
	if strings.HasPrefix(raw, "/") || filepath.IsAbs(raw) || filepath.VolumeName(raw) != "" {
		return "", fmt.Errorf("%w: rel must be relative to the local image root", ErrInvalidRel)
	}
	parts := strings.Split(raw, "/")
	for _, part := range parts {
		if part == "" || part == "." || part == ".." {
			return "", fmt.Errorf("%w: rel contains an empty or dot path segment", ErrInvalidRel)
		}
		if strings.ContainsRune(part, ':') {
			return "", fmt.Errorf("%w: rel contains an invalid character", ErrInvalidRel)
		}
		for _, r := range part {
			if r < 0x20 || r == 0x7f {
				return "", fmt.Errorf("%w: rel contains control characters", ErrInvalidRel)
			}
		}
	}
	clean := strings.Join(parts, "/")
	ext := strings.ToLower(path.Ext(clean))
	if _, ok := allowedImageExtensions[ext]; !ok {
		return "", fmt.Errorf("%w: unsupported image extension %q", ErrInvalidRel, ext)
	}
	return clean, nil
}

// ResolveLocalFile maps a validated rel to a real file below root.  It cleans
// the path, resolves symlinks for both the root and the final target, and
// verifies the target stays inside the resolved root.  Symlinks pointing
// outside the root are rejected even when their lexical path looks clean.
func ResolveLocalFile(root, rel string) (string, os.FileInfo, error) {
	clean, err := ValidateRel(rel)
	if err != nil {
		return "", nil, err
	}
	rootAbs, err := filepath.Abs(root)
	if err != nil {
		return "", nil, fmt.Errorf("%w: resolve local image root: %v", ErrNotFound, err)
	}
	rootReal, err := filepath.EvalSymlinks(rootAbs)
	if err != nil {
		if os.IsNotExist(err) {
			return "", nil, fmt.Errorf("%w: local image root does not exist", ErrNotFound)
		}
		return "", nil, fmt.Errorf("%w: resolve local image root: %v", ErrNotFound, err)
	}
	rootInfo, err := os.Stat(rootReal)
	if err != nil || !rootInfo.IsDir() {
		return "", nil, fmt.Errorf("%w: local image root is not a directory", ErrNotFound)
	}
	candidate := filepath.Clean(filepath.Join(rootReal, filepath.FromSlash(clean)))
	// Defense in depth: ValidateRel already rejected '..'; re-check the joined
	// path lexically before touching the filesystem, then again after resolving
	// symlinks so a link cannot point outside the image root.
	if !isWithinRoot(rootReal, candidate) {
		return "", nil, fmt.Errorf("%w: %s", ErrOutsideRoot, clean)
	}
	targetReal, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		// EvalSymlinks reports os.IsNotExist for a missing file, but a broken
		// intermediate component can surface as ENOTDIR; both are "not found".
		return "", nil, fmt.Errorf("%w: %s", ErrNotFound, clean)
	}
	if !isWithinRoot(rootReal, targetReal) {
		return "", nil, fmt.Errorf("%w: %s", ErrOutsideRoot, clean)
	}
	info, err := os.Stat(targetReal)
	if err != nil {
		return "", nil, fmt.Errorf("%w: %s", ErrNotFound, clean)
	}
	if !info.Mode().IsRegular() {
		return "", nil, fmt.Errorf("%w: %s is not a regular file", ErrNotFound, clean)
	}
	return targetReal, info, nil
}

func isWithinRoot(root, target string) bool {
	rel, err := filepath.Rel(root, target)
	if err != nil {
		return false
	}
	if rel == "." || rel == ".." {
		return false
	}
	if strings.HasPrefix(rel, ".."+string(filepath.Separator)) || filepath.IsAbs(rel) {
		return false
	}
	return true
}

// CleanFilename turns an optional caller-supplied filename into a safe single
// path segment.  Directory prefixes are discarded rather than rejected so a
// delivery copy named "2026/12/16/x.webp" still renders as "x.webp".
func CleanFilename(name string) (string, error) {
	raw := strings.TrimSpace(name)
	if raw == "" {
		return "", fmt.Errorf("%w: filename is empty", ErrInvalidRequest)
	}
	raw = strings.ReplaceAll(raw, "\\", "/")
	if idx := strings.LastIndex(raw, "/"); idx >= 0 {
		raw = raw[idx+1:]
	}
	if raw == "" || raw == "." || raw == ".." {
		return "", fmt.Errorf("%w: invalid filename", ErrInvalidRequest)
	}
	if len(raw) > 200 {
		return "", fmt.Errorf("%w: filename is too long", ErrInvalidRequest)
	}
	for _, r := range raw {
		if r < 0x20 || r == 0x7f {
			return "", fmt.Errorf("%w: filename contains control characters", ErrInvalidRequest)
		}
	}
	return raw, nil
}

var extensionMIME = map[string]string{
	".png":  "image/png",
	".jpg":  "image/jpeg",
	".jpeg": "image/jpeg",
	".webp": "image/webp",
	".gif":  "image/gif",
}

// MIMEType picks a multipart Content-Type: caller-provided types win in the
// caller (Upload), then the filename extension, then content sniffing.
func MIMEType(filename string, data []byte) string {
	if ext := strings.ToLower(path.Ext(filename)); ext != "" {
		if mimeType, ok := extensionMIME[ext]; ok {
			return mimeType
		}
	}
	if len(data) > 0 {
		detected := http.DetectContentType(data)
		if strings.HasPrefix(detected, "image/") {
			return detected
		}
	}
	return "application/octet-stream"
}
