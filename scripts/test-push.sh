#!/bin/sh
# Tests of scripts/push.sh with a fake skopeo: no registry.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
top=$(mktemp -d)
trap 'rm -rf "$top"' EXIT
mkdir "$top/bin"

# Each inspect takes the next line of $FAKE/answers: "missing", "broken" or the
# content of the tag. The last line stays. A copy is only written down.
cat >"$top/bin/skopeo" <<'EOF'
#!/bin/sh
if [ "$1" = copy ]; then
	echo copy >>"$FAKE/copies"
	exit 0
fi
answer=$(head -n 1 "$FAKE/answers")
[ "$(wc -l <"$FAKE/answers")" -le 1 ] || sed -i 1d "$FAKE/answers"
case $answer in
missing) echo "manifest unknown" >&2 && exit 1 ;;
broken) echo "received unexpected HTTP status: 503" >&2 && exit 1 ;;
*) printf %s "$answer" ;;
esac
EOF
chmod +x "$top/bin/skopeo"

want=$(printf %s ours | sha256sum)
want=sha256:${want%% *}

# run <name> <exit status> <copies> <answer>...
run() {
	name=$1 status=$2 copies=$3
	shift 3
	FAKE=$top/$name
	mkdir "$FAKE"
	printf '%s\n' "$@" >"$FAKE/answers"
	: >"$FAKE/copies"
	got=0
	FAKE=$FAKE PUSH_PAUSE=0 PATH="$top/bin:$PATH" \
		sh "$here/push.sh" oci:dir:name registry/repository tag "$want" >"$FAKE/log" 2>&1 || got=$?
	made=$(wc -l <"$FAKE/copies")
	if [ "$got" != "$status" ] || [ "$made" -ne "$copies" ]; then
		echo "$name: exit $got and $made copies, expected $status and $copies" >&2
		cat "$FAKE/log" >&2
		exit 1
	fi
	echo "$name: ok"
}

run "not-there" 0 1 missing missing missing ours
run "there-on-the-second-answer" 1 0 missing theirs
run "same-content" 0 0 ours
run "late-after-the-push" 0 1 missing missing missing missing ours
run "never-after-the-push" 1 1 missing
run "another-error" 1 0 broken
run "another-error-after-missing" 1 0 missing broken
