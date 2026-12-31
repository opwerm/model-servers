package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Everything in the directory goes, and nothing outside it: no link is
// followed, neither one inside nor one in the directory's own place.
func TestEmptyDir(t *testing.T) {
	base := t.TempDir()
	outside := filepath.Join(base, "outside")
	kept := filepath.Join(outside, "kept")
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(os.MkdirAll(outside, 0o700))
	must(os.WriteFile(kept, []byte("x"), 0o600))
	check := func(dir string) {
		t.Helper()
		must(emptyDir(dir))
		info, err := os.Lstat(dir)
		must(err)
		if !info.IsDir() || info.Mode().Perm() != 0o700 {
			t.Errorf("%s: %v", dir, info.Mode())
		}
		if left, err := os.ReadDir(dir); err != nil || len(left) != 0 {
			t.Errorf("%s holds %v %v", dir, left, err)
		}
		if _, err := os.Stat(kept); err != nil {
			t.Fatal("removed outside the directory: ", err)
		}
	}
	dir := filepath.Join(base, "speech-1")
	check(dir) // not there yet
	must(os.MkdirAll(filepath.Join(dir, "gigaam-x", "deeper"), 0o700))
	must(os.WriteFile(filepath.Join(dir, "gigaam-x", "deeper", "pcm"), []byte("x"), 0o600))
	must(os.Symlink(outside, filepath.Join(dir, "to-outside")))
	must(os.Symlink(kept, filepath.Join(dir, "gigaam-x", "to-file")))
	must(os.Chmod(dir, 0o755))
	check(dir)
	for _, target := range []string{outside, kept, filepath.Join(base, "nothing")} {
		must(os.RemoveAll(dir))
		must(os.Symlink(target, dir))
		check(dir)
	}
}

// A container that starts again finds what the last run left.
func TestStartEmptiesSpeechDirs(t *testing.T) {
	h := newHost(t)
	left := h.path("speech-2/gigaam-x")
	if err := os.MkdirAll(left, 0o700); err != nil {
		t.Fatal(err)
	}
	if _, err := h.prepare(t, marshal(t, h.good())); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(left); err == nil {
		t.Error("the recording of the last run is still there")
	}
	// Models 1 and 3 are llama's: they get no directory.
	for _, name := range []string{"speech-1", "speech-3"} {
		if _, err := os.Stat(h.path(name)); err == nil {
			t.Error(name, "was made")
		}
	}
}

func TestTmpEnvironment(t *testing.T) {
	got := strings.Join(tmpEnvironment([]string{"PATH=/bin", "TMPDIR=/x", "TEMP=/y", "TMP=/z", "TMPDIR=/again", "TMPX=1"}, "/d"), " ")
	if got != "PATH=/bin TMPX=1 TMPDIR=/d TEMP=/d TMP=/d" {
		t.Error(got)
	}
}

func TestOwnTmpRefuses(t *testing.T) {
	file := filepath.Join(t.TempDir(), "file")
	if err := os.WriteFile(file, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{nil, {"--", "true"}, {"-dir", "relative", "--", "true"}, {"-dir", "/nothing/here"},
		// The directory cannot be made: no engine, which would write to /tmp.
		{"-dir", filepath.Join(file, "speech-1"), "--", "/bin/true"}} {
		if status, err := runOwnTmp(args); err == nil || status != 2 {
			t.Errorf("%q: status %d, %v", args, status, err)
		}
	}
}
