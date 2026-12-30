// The memory check before a load, when "min_free_mib" is set: llama-swap starts
// each engine through gate-start, which becomes the engine only if the node has
// the memory. It is a guard, not a reservation: two models that load at the
// same moment can each see the same memory as free.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	// guardMode is the first argument that selects this mode.
	guardMode = "guard"
	// The memory of a model that has just stopped takes a moment to come back.
	memoryWait = 5 * time.Second
	memoryPoll = 100 * time.Millisecond
	// The copy of stderr for the guard's line gets this number or a higher one.
	logFDFrom = 100
)

type guard struct {
	model             string
	needMiB           int
	meminfo, oomScore string
	wait              time.Duration
	log               io.Writer
	become            func() error // the exec of the engine
}

func (g guard) run() error {
	// The kernel takes an engine first, not another program of the node.
	if err := raise(g.oomScore); err != nil {
		g.say("oom_score_adj cannot be raised: " + pathless(err).Error())
	}
	for deadline := time.Now().Add(g.wait); ; time.Sleep(memoryPoll) {
		have, err := availableMiB(g.meminfo)
		if err != nil {
			return g.refuse(err)
		}
		if have >= g.needMiB {
			break
		}
		if !time.Now().Before(deadline) {
			return g.refuse(fmt.Errorf("%d MiB needed, %d MiB available", g.needMiB, have))
		}
	}
	if err := g.become(); err != nil {
		return g.refuse(fmt.Errorf("the engine cannot be run: %w", err))
	}
	return nil
}

func (g guard) say(what string) {
	line := fmt.Sprintf("gate-start: model %s: %s\n", g.model, what)
	if _, err := io.WriteString(g.log, line); err != nil {
		io.WriteString(os.Stderr, line)
	}
}

func (g guard) refuse(err error) error {
	g.say("not started: " + err.Error())
	return err
}

// raise writes the highest score; it does not make the file.
func raise(path string) error {
	f, err := os.OpenFile(path, os.O_WRONLY, 0)
	if err != nil {
		return err
	}
	_, err = f.WriteString("1000")
	return errors.Join(err, f.Close())
}

// availableMiB reads MemAvailable of /proc/meminfo, which is in kB.
func availableMiB(path string) (int, error) {
	raw, err := os.ReadFile(path)
	if err == nil {
		for line := range strings.Lines(string(raw)) {
			if f := strings.Fields(line); len(f) == 3 && f[0] == "MemAvailable:" && f[2] == "kB" {
				if kb, err := strconv.Atoi(f[1]); err == nil && kb >= 0 {
					return kb / 1024, nil
				}
			}
		}
	}
	return 0, errors.New("MemAvailable cannot be read")
}

// runGuard is the mode as llama-swap calls it: flags, "--", the engine's
// command. It returns only when the engine was not started.
func runGuard(args []string) error {
	fs := flag.NewFlagSet(guardMode, flag.ContinueOnError)
	g := guard{wait: memoryWait, log: os.Stderr}
	fs.StringVar(&g.model, "model", "", "the model's name")
	fs.IntVar(&g.needMiB, "need-mib", 0, "the memory that must be available")
	fs.StringVar(&g.meminfo, "meminfo", "", "the file with MemAvailable")
	fs.StringVar(&g.oomScore, "oom-score-adj", "", "the file of the score")
	logFD := fs.Int("log-fd", 0, "where the gate's own log is")
	if err := fs.Parse(args); err != nil {
		return err
	}
	argv := fs.Args()
	if len(argv) == 0 || g.needMiB <= 0 {
		return errors.New("guard: no command or no memory")
	}
	if *logFD >= logFDFrom {
		syscall.CloseOnExec(*logFD) // the engine does not get it
		g.log = os.NewFile(uintptr(*logFD), "log")
	}
	g.become = func() error { return syscall.Exec(argv[0], argv, os.Environ()) }
	return g.run()
}

// logCopy returns a copy of stderr that llama-swap inherits and hands on to
// what it starts. A guard's own stderr is the engine's log, which is off unless
// "log_engines" is set; its line must reach the gate's log.
func logCopy() (int, error) {
	fd, _, errno := syscall.Syscall(syscall.SYS_FCNTL, uintptr(syscall.Stderr), syscall.F_DUPFD, logFDFrom)
	if errno != 0 {
		return 0, fmt.Errorf("the log cannot be copied: %w", errno)
	}
	return int(fd), nil
}
