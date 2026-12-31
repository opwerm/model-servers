package main

import (
	"os/exec"
	"syscall"
	"testing"
	"time"
)

// Never a signal to more than one engine's group.
func TestStopRefuses(t *testing.T) {
	for _, args := range [][]string{nil, {""}, {"x"}, {"0"}, {"1"}, {"-1"}, {"-5"}, {"${PID}"}, {"2", "3"}, {"1", "own-tmp"}, {"-1", "own-tmp"}, {"own-tmp"}} {
		if runStop(args) == nil {
			t.Errorf("%q was taken", args)
		}
	}
}

// The engine goes at SIGTERM and a child of its group does not. In the image
// such a child can also be a zombie that nobody reaps (llama-swap is PID 1), so
// the group looks alive: once the engine is gone there is nothing to wait for.
func TestStopGroupEngineGone(t *testing.T) {
	cmd := exec.Command("sh", "-c", "(trap '' TERM; echo ready; exec sleep 60) & wait")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) })
	if _, err := out.Read(make([]byte, 8)); err != nil {
		t.Fatal(err)
	}
	go cmd.Wait() // reaps the engine, as llama-swap does
	t0 := time.Now()
	if err := stopGroup(cmd.Process.Pid, 10*time.Second); err != nil {
		t.Fatal(err)
	}
	if took := time.Since(t0); took > 3*time.Second {
		t.Error("took", took)
	}
	// The child is another's to reap, which takes a moment.
	for deadline := time.Now().Add(5 * time.Second); syscall.Kill(-cmd.Process.Pid, 0) == nil; time.Sleep(10 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatal("the child still runs")
		}
	}
}

// A group of this test's own that ignores SIGTERM, with a child: both are gone,
// and soon after the grace. A group that has gone already is no error.
func TestStopGroup(t *testing.T) {
	cmd := exec.Command("sh", "-c", "trap '' TERM; sleep 60 & echo ready; wait")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	if _, err := out.Read(make([]byte, 8)); err != nil {
		t.Fatal(err)
	}
	ended := make(chan error, 1)
	go func() { ended <- cmd.Wait() }()
	t0 := time.Now()
	if err := stopGroup(cmd.Process.Pid, 300*time.Millisecond); err != nil {
		t.Fatal(err)
	}
	select {
	case <-ended: // also the child has closed the pipe's other end
	case <-time.After(5 * time.Second):
		t.Fatal("still running")
	}
	if took := time.Since(t0); took < 300*time.Millisecond || took > 3*time.Second {
		t.Error("took", took)
	}
	if err := stopGroup(cmd.Process.Pid, time.Second); err != nil {
		t.Error("a group that has ended:", err)
	}
}
