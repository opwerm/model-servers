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
	// A speech engine has this program in front of it (owntmp.go), which kills
	// the engine after stopGrace itself and then empties its directory. It gets
	// this much more before it is killed too.
	tmpMargin = 3 * time.Second
)

// runStop is the mode as llama-swap calls it, with the pid of what it started,
// and "own-tmp" when that is owntmp.go's mode. llama-swap starts it as the
// leader of a process group of its own, so the group has the same number.
func runStop(args []string) error {
	pid, grace, err := stopArgs(args)
	if err != nil {
		return err
	}
	return stopGroup(pid, grace)
}

// stopArgs reads runStop's arguments: whom to stop, and what it gets to end.
func stopArgs(args []string) (pid int, grace time.Duration, err error) {
	grace = stopGrace
	if len(args) == 2 && args[1] == tmpMode {
		grace, args = grace+tmpMargin, args[:1]
	}
	if len(args) != 1 {
		return 0, 0, errors.New("stop: want one process id")
	}
	pid, err = strconv.Atoi(args[0])
	if err != nil || pid <= 1 { // -1 and 0 would name other processes
		return 0, 0, errors.New("stop: not a process id")
	}
	return pid, grace, nil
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
