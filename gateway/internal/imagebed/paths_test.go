package imagebed

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestValidateRelAcceptsSafePaths(t *testing.T) {
	for _, rel := range []string{
		"2026/12/16/x.png",
		"2026/12/16/x.JPG",
		"a.jpeg",
		"a/b/c.webp",
		"a/b/c.gif",
		"2026-12-16_123_abcdef.png",
	} {
		clean, err := ValidateRel(rel)
		if err != nil {
			t.Fatalf("%q: unexpected error: %v", rel, err)
		}
		if clean != rel {
			t.Fatalf("%q: normalized to %q", rel, clean)
		}
	}
}

func TestValidateRelRejectsUnsafePaths(t *testing.T) {
	cases := []string{
		"",
		"   ",
		"/etc/passwd.png",
		"../secret.png",
		"2026/../secret.png",
		"2026/./x.png",
		"2026//x.png",
		`2026\12\x.png`,
		`..\secret.png`,
		"C:/images/x.png",
		"C:images/x.png",
		"2026/12/x.png:stream",
		"2026/12/x.txt",
		"2026/12/x",
		"2026/12/x.png\x00.png",
		"2026/12/x\n.png",
		strings.Repeat("a/", 300) + "x.png",
	}
	for _, rel := range cases {
		if _, err := ValidateRel(rel); err == nil {
			t.Fatalf("%q: expected ErrInvalidRel", rel)
		} else if !errors.Is(err, ErrInvalidRel) {
			t.Fatalf("%q: want ErrInvalidRel, got %v", rel, err)
		}
	}
}

func TestResolveLocalFile(t *testing.T) {
	root := t.TempDir()
	data := []byte("\x89PNG\r\n\x1a\nresolved")
	written := writeTempImage(t, root, "2026/12/16/x.png", data)

	resolved, info, err := ResolveLocalFile(root, "2026/12/16/x.png")
	if err != nil {
		t.Fatalf("resolve: %v", err)
	}
	want, err := filepath.EvalSymlinks(written)
	if err != nil {
		t.Fatalf("eval want: %v", err)
	}
	if resolved != want {
		t.Fatalf("resolved path: got %q want %q", resolved, want)
	}
	if info.Size() != int64(len(data)) {
		t.Fatalf("size: got %d", info.Size())
	}
}

func TestResolveLocalFileMissing(t *testing.T) {
	root := t.TempDir()
	if _, _, err := ResolveLocalFile(root, "2026/12/16/missing.png"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("want ErrNotFound, got %v", err)
	}
	missingRoot := filepath.Join(t.TempDir(), "does-not-exist")
	if _, _, err := ResolveLocalFile(missingRoot, "x.png"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("missing root: want ErrNotFound, got %v", err)
	}
}

func TestResolveLocalFileRejectsTraversal(t *testing.T) {
	root := t.TempDir()
	outside := filepath.Join(t.TempDir(), "secret.png")
	if err := os.WriteFile(outside, []byte("secret"), 0o644); err != nil {
		t.Fatalf("write outside: %v", err)
	}
	// Lexical traversal never reaches ResolveLocalFile's filesystem step.
	if _, _, err := ResolveLocalFile(root, "../secret.png"); !errors.Is(err, ErrInvalidRel) {
		t.Fatalf("lexical traversal: want ErrInvalidRel, got %v", err)
	}
}

func TestResolveLocalFileRejectsSymlinkOutsideRoot(t *testing.T) {
	root := t.TempDir()
	outsideDir := t.TempDir()
	outsideFile := filepath.Join(outsideDir, "secret.png")
	if err := os.WriteFile(outsideFile, []byte("secret"), 0o644); err != nil {
		t.Fatalf("write outside: %v", err)
	}
	link := filepath.Join(root, "2026", "12", "16", "escape.png")
	if err := os.MkdirAll(filepath.Dir(link), 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	if err := os.Symlink(outsideFile, link); err != nil {
		t.Skipf("symlink not supported on this platform: %v", err)
	}
	_, _, err := ResolveLocalFile(root, "2026/12/16/escape.png")
	if !errors.Is(err, ErrOutsideRoot) {
		t.Fatalf("symlink escape: want ErrOutsideRoot, got %v", err)
	}
}

func TestResolveLocalFileAllowsSymlinkInsideRoot(t *testing.T) {
	root := t.TempDir()
	target := writeTempImage(t, root, "2026/12/16/real.png", []byte("\x89PNG\r\n\x1a\nreal"))
	link := filepath.Join(root, "2026", "12", "16", "alias.png")
	if err := os.Symlink(target, link); err != nil {
		t.Skipf("symlink not supported on this platform: %v", err)
	}
	resolved, _, err := ResolveLocalFile(root, "2026/12/16/alias.png")
	if err != nil {
		t.Fatalf("in-root symlink: %v", err)
	}
	want, err := filepath.EvalSymlinks(target)
	if err != nil {
		t.Fatalf("eval target: %v", err)
	}
	if resolved != want {
		t.Fatalf("resolved: got %q want %q", resolved, want)
	}
}

func TestResolveLocalFileRejectsDirectoryAlias(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "2026", "12", "16", "dir.png"), 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	if _, _, err := ResolveLocalFile(root, "2026/12/16/dir.png"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("directory rel: want ErrNotFound, got %v", err)
	}
}

func TestCleanFilename(t *testing.T) {
	for input, want := range map[string]string{
		"x.png":              "x.png",
		"2026/12/16/x.webp":  "x.webp",
		`2026\12\16\x.webp`:  "x.webp",
		"  spaced name.png ": "spaced name.png",
	} {
		got, err := CleanFilename(input)
		if err != nil {
			t.Fatalf("%q: unexpected error: %v", input, err)
		}
		if got != want {
			t.Fatalf("%q: got %q want %q", input, got, want)
		}
	}
	for _, input := range []string{"", "   ", "/", "..", ".", "a\x00b.png", "a\nb.png", strings.Repeat("x", 201) + ".png"} {
		if _, err := CleanFilename(input); err == nil {
			t.Fatalf("%q: expected error", input)
		}
	}
}

func TestMIMEType(t *testing.T) {
	if got := MIMEType("x.png", nil); got != "image/png" {
		t.Fatalf("png: %q", got)
	}
	if got := MIMEType("x.JPG", nil); got != "image/jpeg" {
		t.Fatalf("jpg: %q", got)
	}
	if got := MIMEType("x.webp", nil); got != "image/webp" {
		t.Fatalf("webp: %q", got)
	}
	if got := MIMEType("x.gif", nil); got != "image/gif" {
		t.Fatalf("gif: %q", got)
	}
	if got := MIMEType("x.bin", []byte("\x89PNG\r\n\x1a\nfake")); got != "image/png" {
		t.Fatalf("sniffed png: %q", got)
	}
	if got := MIMEType("x.bin", []byte("not an image")); got != "application/octet-stream" {
		t.Fatalf("unknown: %q", got)
	}
}

func TestDefaultLocalRoot(t *testing.T) {
	t.Setenv("IMAGEBED_LOCAL_ROOT", "")
	t.Setenv("QINGMENG_DATA_DIR", "")
	t.Setenv("DATA_DIR", "")
	if got := DefaultLocalRoot(); got != filepath.Join("data", "images") {
		t.Fatalf("default root: got %q", got)
	}

	dataDir := filepath.Join(t.TempDir(), "data")
	t.Setenv("DATA_DIR", dataDir)
	if got := DefaultLocalRoot(); got != filepath.Join(dataDir, "images") {
		t.Fatalf("DATA_DIR root: got %q", got)
	}

	qingmeng := filepath.Join(t.TempDir(), "qingmeng")
	t.Setenv("QINGMENG_DATA_DIR", qingmeng)
	if got := DefaultLocalRoot(); got != filepath.Join(qingmeng, "images") {
		t.Fatalf("QINGMENG_DATA_DIR precedence: got %q", got)
	}

	override := filepath.Join(t.TempDir(), "custom-images")
	t.Setenv("IMAGEBED_LOCAL_ROOT", override)
	if got := DefaultLocalRoot(); got != override {
		t.Fatalf("IMAGEBED_LOCAL_ROOT override: got %q", got)
	}
}
