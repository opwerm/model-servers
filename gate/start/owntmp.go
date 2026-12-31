// The temporary files of a speech engine. whisper-server and gigaam-server write
// uploads and decoded sound to disk, and gigaam-server removes every
// /tmp/gigaam-* when it starts and ends. So each speech model has a directory
// of its own, and this program stays in front of its engine: it empties the
// directory before the engine starts and after it has ended, however it ended.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	// tmpMode is the first argument that selects this mode.
	tmpMode = "own-tmp"
	// How long what is left of the engine's group has to go after SIGKILL.
	restWait = 2 * time.Second
)

// speechDir is the directory of the speech model at this place in the settings.
// The place, not the name: a name is the host's choice.
func speechDir(tmp string, place int) string {
	return filepath.Join(tmp, "speech-"+strconv.Itoa(place+1))
}

// emptyDir makes dir, a directory that only this user may open, with nothing in
// it. No link is followed: a link in the place of dir is removed, not what it
// points at, and os.Root keeps the removal inside dir.
func emptyDir(dir string) error {
	switch info, err := os.Lstat(dir); {
	case errors.Is(err, fs.ErrNotExist):
	case err != nil:
		return err
	case !info.IsDir():
		if err := os.Remove(dir); err != nil {
			return err
		}
	}
	if err := os.Mkdir(dir, 0o700); err != nil && !errors.Is(err, fs.ErrExist) {
		return err
	}
	if err := os.Chmod(dir, 0o700); err != nil {
		return err
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return err
	}
	defer root.Close()
	d, err := root.Open(".")
	if err != nil {
		return err
	}
	defer d.Close()
	names, err := d.Readdirnames(-1)
	if err != nil {
		return err
	}
	for _, name := range names {
		if err := root.RemoveAll(name); err != nil {
			return err
		}
	}
	return nil
}

// tmpEnvironment points every name that Python and others read for the place of
// temporary files at dir, whatever the container's environment says.
func tmpEnvironment(env []string, dir string) []string {
	names := []string{"TMPDIR", "TEMP", "TMP"}
	out := slices.DeleteFunc(slices.Clone(env), func(v string) bool {
		name, _, _ := strings.Cut(v, "=")
		return slices.Contains(names, name)
	})
	for _, name := range names {
		out = append(out, name+"="+dir)
	}
	return out
}

// runOwnTmp is the mode as llama-swap calls it: "-dir <directory> --" and the
// engine's command (or the guard in front of it). It returns the exit status.
func runOwnTmp(args []string) (int, error) {
	flags := flag.NewFlagSet(tmpMode, flag.ContinueOnError)
	dir := flags.String("dir", "", "the engine's directory for temporary files")
	if err := flags.Parse(args); err != nil {
		return 2, err
	}
	argv := flags.Args()
	if len(argv) == 0 || !filepath.IsAbs(*dir) {
		return 2, errors.New("own-tmp: no command or no directory")
	}
	// Before the engine can be told to stop: it must not be missed.
	signals := make(chan os.Signal, 2)
	signal.Notify(signals, syscall.SIGTERM, syscall.SIGINT)
	return runEngine(signals, *dir, argv)
}

// runEngine empties the directory, runs the engine until it ends and empties the
// directory again. signals holds what tells this program to stop.
func runEngine(signals <-chan os.Signal, dir string, argv []string) (int, error) {
	// Without it Python would write to /tmp and say nothing.
	if err := emptyDir(dir); err != nil {
		return 2, fmt.Errorf("own-tmp: the directory cannot be made: %w", pathless(err))
	}
	cmd := exec.Command(argv[0], argv[1:]...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	cmd.Env = tmpEnvironment(os.Environ(), dir)
	// The engine does not live on if this program is killed alone. The signal
	// is tied to the thread that starts it, so that thread stays.
	runtime.LockOSThread()
	cmd.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
	// Told to stop before there is an engine: it would not get that signal, so
	// none is started.
	select {
	case sig := <-signals:
		number, _ := sig.(syscall.Signal)
		return 128 + int(number), nil
	default:
	}
	if err := cmd.Start(); err != nil {
		return 2, fmt.Errorf("own-tmp: the engine cannot be run: %w", pathless(err))
	}
	ended := make(chan error, 1)
	go func() { ended <- cmd.Wait() }()
	var late <-chan time.Time
	for running := true; running; {
		select {
		case <-ended:
			running = false
		case <-signals:
			// The engine is in the same process group and got the signal too.
			if late == nil {
				late = time.After(stopGrace)
			}
		case <-late:
			cmd.Process.Kill()
		}
	}
	// An ffmpeg of the engine can still be writing.
	killRest()
	status := cmd.ProcessState.ExitCode()
	if w, ok := cmd.ProcessState.Sys().(syscall.WaitStatus); ok && w.Signaled() {
		status = 128 + int(w.Signal())
	}
	if err := emptyDir(dir); err != nil {
		return status, fmt.Errorf("own-tmp: the directory cannot be emptied: %w", pathless(err))
	}
	return status, nil
}

// killRest ends every other process of this program's group, and only when this
// program leads it, as it does under llama-swap.
func killRest() {
	self := os.Getpid()
	if syscall.Getpgrp() != self {
		return
	}
	for deadline := time.Now().Add(restWait); ; time.Sleep(10 * time.Millisecond) {
		rest := groupMembers(self)
		if len(rest) == 0 || time.Now().After(deadline) {
			return
		}
		for _, pid := range rest {
			syscall.Kill(pid, syscall.SIGKILL)
		}
	}
}

// groupMembers lists the running processes of a group but its leader. A zombie
// writes nothing and llama-swap reaps no orphans, so zombies are not counted.
func groupMembers(group int) (pids []int) {
	files, _ := filepath.Glob("/proc/[0-9]*/stat")
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			continue
		}
		// pid (name) state ppid pgrp: the name may hold anything.
		at := strings.LastIndexByte(string(raw), ')')
		fields := strings.Fields(string(raw[at+1:]))
		pid, err := strconv.Atoi(filepath.Base(filepath.Dir(f)))
		if err != nil || pid == group || len(fields) < 3 || fields[0] == "Z" || fields[2] != strconv.Itoa(group) {
			continue
		}
		pids = append(pids, pid)
	}
	return pids
}
