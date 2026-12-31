// How an engine is stopped. llama-swap sends SIGTERM and, at a swap, waits its
// healthCheckTimeout ("load_timeout_s", ten minutes by default) before SIGKILL:
// an engine that is wedged would hold every waiting request that long. So each
// model has a "cmdStop", which is this program.
package main

import (
	"errors"
	"fmt"
	"strconv"
	"syscall"
	"time"
)

const (
	// stopMode is the first argument that selects this mode.
	stopMode = "stop-engine"
	// What an engine gets to end by itself after SIGTERM.
	stopGrace = 10 * time.Second
	stopPoll  = 50 * time.Millisecond
)

// runStop is the mode as llama-swap calls it, with the engine's pid. llama-swap
// starts each engine as the leader of a process group of its own, so the group
// has the same number.
func runStop(args []string) error {
	if len(args) != 1 {
		return errors.New("stop: want one process id")
	}
	pid, err := strconv.Atoi(args[0])
	if err != nil || pid <= 1 { // -1 and 0 would name other processes
		return errors.New("stop: not a process id")
	}
	return stopGroup(pid, stopGrace)
}

// stopGroup waits for the engine, at most for grace, then sends SIGKILL to what
// is left of its group. It does not wait for the group: llama-swap is PID 1 and
// reaps no orphans, so a child that ends after its engine stays a zombie, and
// the group looks alive.
func stopGroup(pid int, grace time.Duration) error {
	if err := signalGroup(pid, syscall.SIGTERM); err != nil {
		return err
	}
	for deadline := time.Now().Add(grace); time.Now().Before(deadline); time.Sleep(stopPoll) {
		if errors.Is(syscall.Kill(pid, 0), syscall.ESRCH) {
			break
		}
	}
	return signalGroup(pid, syscall.SIGKILL)
}

// A group that has ended already is what was asked for.
func signalGroup(pid int, sig syscall.Signal) error {
	if err := syscall.Kill(-pid, sig); err != nil && !errors.Is(err, syscall.ESRCH) {
		return fmt.Errorf("stop: %w", err)
	}
	return nil
}
