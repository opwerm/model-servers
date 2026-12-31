package main

import (
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// A stop that arrives while the directory is being made: no engine is started,
// which would not get that signal.
func TestOwnTmpStoppedBeforeStart(t *testing.T) {
	dir := t.TempDir()
	mark := filepath.Join(dir, "started")
	signals := make(chan os.Signal, 2)
	signals <- syscall.SIGTERM
	status, err := runEngine(signals, filepath.Join(dir, "speech-1"), []string{"/bin/sh", "-c", `: >"$1"`, "sh", mark})
	if err != nil || status != 128+int(syscall.SIGTERM) {
		t.Errorf("status %d, %v", status, err)
	}
	if _, err := os.Stat(mark); err == nil {
		t.Error("the engine was started")
	}
}

// What llama-swap learns of the engine's end: its exit status, or 128 and the
// signal that ended it.
func TestOwnTmpStatus(t *testing.T) {
	for script, want := range map[string]int{
		"exit 0":        0,
		"exit 70":       70,
		"kill -KILL $$": 128 + int(syscall.SIGKILL),
		// Not a signal that writes a core file into the source tree.
		"kill -HUP $$": 128 + int(syscall.SIGHUP),
	} {
		status, err := runEngine(make(chan os.Signal), filepath.Join(t.TempDir(), "speech-1"), []string{"/bin/sh", "-c", script})
		if err != nil || status != want {
			t.Errorf("%q: status %d, %v, want %d", script, status, err, want)
		}
	}
}

// TestMain lets a test run this mode as a process of its own, to kill it.
func TestMain(m *testing.M) {
	if dir := os.Getenv("GATE_TEST_OWN_TMP"); dir != "" {
		status, _ := runOwnTmp([]string{"-dir", dir, "--", "/bin/sh", "-c", `echo $$ >"$1.new" && mv "$1.new" "$1" && exec sleep 60`, "sh", os.Getenv("GATE_TEST_PID_FILE")})
		os.Exit(status)
	}
	os.Exit(m.Run())
}

// gone says whether a process has ended; one that nobody has reaped has too.
func gone(pid int) bool {
	raw, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat")
	if errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ESRCH) {
		return true
	}
	at := strings.LastIndexByte(string(raw), ')')
	return err == nil && strings.HasPrefix(string(raw[at+1:]), " Z")
}

// The engine does not live on when this program alone is killed.
func TestOwnTmpKilledTakesEngine(t *testing.T) {
	dir := t.TempDir()
	pidFile := filepath.Join(dir, "pid")
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(self)
	cmd.Env = append(os.Environ(), "GATE_TEST_OWN_TMP="+filepath.Join(dir, "speech-1"), "GATE_TEST_PID_FILE="+pidFile)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	// A group of this test's own: whatever is left of it goes.
	t.Cleanup(func() {
		syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		cmd.Wait()
	})
	wait := func(what string, done func() bool) {
		t.Helper()
		for deadline := time.Now().Add(5 * time.Second); !done(); time.Sleep(10 * time.Millisecond) {
			if time.Now().After(deadline) {
				t.Fatal(what)
			}
		}
	}
	pid := 0
	wait("no engine", func() bool {
		raw, err := os.ReadFile(pidFile)
		if err != nil {
			return false
		}
		pid, err = strconv.Atoi(strings.TrimSpace(string(raw)))
		return err == nil
	})
	if gone(pid) {
		t.Fatal("the engine does not run")
	}
	if err := cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	wait("the engine still runs", func() bool { return gone(pid) })
}

// The stopper gives a speech engine's gate-start longer than the engine, which
// that program kills itself and then empties its directory.
func TestStopGrace(t *testing.T) {
	for _, c := range []struct {
		args []string
		want time.Duration
	}{
		{[]string{"42"}, stopGrace},
		{[]string{"42", tmpMode}, stopGrace + 3*time.Second},
	} {
		pid, grace, err := stopArgs(c.args)
		if err != nil || pid != 42 || grace != c.want {
			t.Errorf("%q: %d, %v, %v", c.args, pid, grace, err)
		}
	}
}
