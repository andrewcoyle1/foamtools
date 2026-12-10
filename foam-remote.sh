#!/bin/bash
# foam-remote.sh - lives on the run host (the Mac mini: ~/foam-remote.sh; a Linux box or
# WSL works too). Called by `foamtools push/run/...` (over SSH, or directly for a local
# host); can also be used directly on the host.
#
#   foam-remote.sh run    <case> ["command"]   start a job (default ./Allrun, refused if an
#                                               earlier run's logs are there), survives disconnect
#   foam-remote.sh queue  <study> [--clean] <case>...  a study's cases one after another
#                                               (--clean: each Allclean first); status/watch/
#                                               stop take the study
#   foam-remote.sh status <case>               running or not, tail of newest log, memory
#   foam-remote.sh watch  <case> [log]          dashboard redrawn every 0.5 s until the job ends:
#                                               step, iteration, residuals, T range; log: raw log
#   foam-remote.sh frame  <case>               one dashboard frame, plain, with @key lines
#                                               first (the SOLIDWORKS add-in's Watch window)
#   foam-remote.sh settled <case>              has every watched output settled? (cases built
#                                               with stop_when_settled; run stops them itself)
#   foam-remote.sh mpitest <case>              which Open MPI settings let a parallel run start
#                                               (needs the case decomposed: processor*)
#   foam-remote.sh stop   <case>               kill the job and everything it started (incl. mpirun)
#   foam-remote.sh pack   <case> [-]           reconstructPar if needed, tar results for pulling
#                                               (-: write the archive to stdout, keep no file)
#   foam-remote.sh unpack <case>               read a pushed case (tar.gz) from stdin into ~/cases
#   foam-remote.sh list                        list cases in ~/cases
#   foam-remote.sh cat    <case> [file [n|all]] a case's files, or one (last n lines); read only
#   foam-remote.sh shell                      interactive bash with OpenFOAM loaded, in ~/cases

# Use Homebrew's bash (same one the 'of' alias uses), not macOS's old /bin/bash 3.2.
# SSH commands don't load ~/.zprofile, so Homebrew isn't on PATH - use the full path.
if [ -z "${FOAM_REEXEC:-}" ] && [ -x /opt/homebrew/bin/bash ] && [ "$BASH" != /opt/homebrew/bin/bash ]; then
    FOAM_REEXEC=1 exec /opt/homebrew/bin/bash "$0" "$@"
fi
unset FOAM_REEXEC  # children (jobs, 'shell') decide for themselves

# This script by absolute path: jobs re-run it after cd-ing into a case.
case "$0" in /* | [A-Za-z]:[/\\]*) SELF=$0 ;; *) SELF=$PWD/$0 ;; esac

CASES="${FOAM_CASES:-$HOME/cases}"
FOAM_ENV="${FOAM_ENV:-$HOME/of-esi-env.sh}"
case "$CASES" in /* | [A-Za-z]:[/\\]*) ;; *) CASES=$HOME/$CASES ;; esac  # jobs cd into it
case "$FOAM_ENV" in /* | [A-Za-z]:[/\\]*) ;; *) FOAM_ENV=$HOME/$FOAM_ENV ;; esac
FOAM_VOL="${FOAM_VOL:-/Volumes/OpenFOAM-v2512}"
FOAM_DMG="/Applications/OpenFOAM-v2512.app/Contents/Resources/OpenFOAM-v2512.dmg"
export BASH_SILENCE_DEPRECATION_WARNING=1

action="${1:-}"
name="${2:-}"
cmd="${3:-./Allrun}"

usage() { sed -n '2,26p' "$0"; exit 1; }

# The OpenFOAM disk image isn't mounted after a reboot or when nobody has opened the app.
# Only on macOS: elsewhere OpenFOAM is installed normally and FOAM_ENV loads it.
mountfoam() {
    [ -f "$FOAM_VOL/etc/bashrc" ] && return 0
    [ -f "$FOAM_DMG" ] || return 0
    echo "Mounting the OpenFOAM disk image..."
    hdiutil attach -quiet -noverify -nobrowse "$FOAM_DMG" 2> /dev/null
    if [ ! -f "$FOAM_VOL/etc/bashrc" ]; then
        echo "Could not mount $FOAM_DMG - on the Mac, run 'openfoam -version' once, then try again."
        exit 1
    fi
}

loadfoam() { mountfoam; source "$FOAM_ENV" > /dev/null; mpi_path; }

# Before starting a job: the script that loads OpenFOAM must exist, or every job dies
# at its first line with the reason buried in log.remote.
need_env() {
    mountfoam
    [ -f "$FOAM_ENV" ] && return 0
    echo "No OpenFOAM environment script at $FOAM_ENV: set env: in the host's entry in"
    echo "~/.foamtools.yaml (on the PC) to the script that loads OpenFOAM on this host."
    exit 1
}

# The OpenFOAM app (gerlero/homebrew-openfoam) keeps its MPI Pstream in lib/openmpi,
# but WM_MPLIB=SYSTEMOPENMPI (in ~/of-esi-env.sh) points the library path at
# lib/sys-openmpi, which it doesn't have, so the only Pstream found is lib/dummy and
# parallel runs fail ("The dummy Pstream library cannot be used in parallel mode").
# RunFunctions rebuilds DYLD_LIBRARY_PATH from FOAM_LD_LIBRARY_PATH (macOS clears it
# for /bin/sh), so lib/openmpi goes first in both. Serial runs never start MPI.
mpi_path() {
    local lib="$FOAM_LIBBIN/openmpi"
    if [ -n "${FOAM_LIBBIN:-}" ] && [ ! -d "$FOAM_LIBBIN/${FOAM_MPI:-none}" ] && [ -d "$lib" ]; then
        export FOAM_LD_LIBRARY_PATH="$lib${FOAM_LD_LIBRARY_PATH:+:$FOAM_LD_LIBRARY_PATH}"
        export DYLD_LIBRARY_PATH="$lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
    fi
}

# keeps the Mac awake while a job runs; nothing elsewhere
# -i alone held only idle sleep off: a Mac asleep when the job was started over ssh (sleep
# 1 min in its Energy settings) ran it in maintenance dark wakes, back to sleep every ~45 s
# with the cable link down each time (10 Dec 2026: 87 sleeps, ~25 % of the run's wall time
# lost, ssh "banner exchange: Connection aborted"). -s holds system sleep off on AC power;
# wake_up declares user activity, so a dark wake becomes a full one.
AWAKE=""
[ -x /usr/bin/caffeinate ] && AWAKE="/usr/bin/caffeinate -i -s"
wake_up() { [ -x /usr/bin/caffeinate ] && /usr/bin/caffeinate -u -t 5 > /dev/null 2>&1 & }

need_case() {
    case "$name" in ..* | */..* | /*) echo "Bad case name '$name'"; exit 1 ;; esac
    if [ -z "$name" ] || [ ! -d "$CASES/$name" ]; then
        echo "No case '$name' in $CASES. Cases there:"
        ls -1 "$CASES" 2> /dev/null
        exit 1
    fi
    cd "$CASES/$name" || exit 1
}

# A log an earlier run left (not log.remote, which every job rewrites): Allrun's
# runApplication skips each step whose log exists, so the old results would stand.
stale_log() { ls log.* 2> /dev/null | grep -v '^log\.remote$' | head -n 1; }

# A pid file names a live job only if that process also started when the job did
# (<pidfile>.start): a pid file that came back with a pulled case, or outlived a reboot,
# can name an unrelated process now, which 'stop' would otherwise kill.
proc_start() { LC_ALL=C TZ=UTC0 ps -p "$1" -o lstart= 2> /dev/null | tr -s ' '; }
alive() {  # <pidfile>
    local pid
    pid=$(cat "$1" 2> /dev/null) || return 1
    [ -n "$pid" ] && kill -0 "$pid" 2> /dev/null || return 1
    [ -f "$1.start" ] && [ "$(proc_start "$pid")" = "$(cat "$1.start")" ]
}
write_pid() { echo "$2" > "$1"; proc_start "$2" > "$1.start"; }  # <pidfile> <pid>
is_running() { alive .remote.pid; }
queue_running() { alive .queue.pid; }
# The settle watcher checks only every SETTLE_EVERY s: one left from a stopped run
# would take the next run's .remote.pid for its own job.
stop_watcher() {
    alive .settle.pid && kill "$(cat .settle.pid)" 2> /dev/null
    rm -f .settle.pid .settle.pid.start
}

# Start the job (and its settle watcher) in the current case folder, in the background.
# Sets job_pid. Files copied from Windows lose the executable bit and may have CRLF
# endings: fixed for All* scripts. Appending (>>) so the settle watcher's note isn't
# overwritten by the job's own output.
start_job() {
    local f
    for f in All*; do
        [ -f "$f" ] || continue
        tr -d '\r' < "$f" > "$f.tmp" && mv "$f.tmp" "$f"
        chmod +x "$f"
    done
    stop_watcher
    wake_up
    : > log.remote
    nohup $AWAKE "$BASH" "$SELF" job "$name" "$cmd" >> log.remote 2>&1 < /dev/null &
    job_pid=$!
    write_pid .remote.pid "$job_pid"
    if [ -f system/settle ]; then
        rm -f settle.log .settle.status
        nohup "$BASH" "$SELF" settle-watch "$name" > /dev/null 2>&1 < /dev/null &
        write_pid .settle.pid $!
    fi
}

# The case a queue is on: the last 'start' line of its queue.log.
queue_current() { awk '$2 == "start" { c = $3 } END { print c }' queue.log 2> /dev/null; }

killtree() {
    local child
    for child in $(pgrep -P "$1"); do killtree "$child"; done
    kill "$1" 2> /dev/null
}

# stop_when_settled. foamtools writes system/settle: a window (iterations) and, per
# watched series, its output file, patch ("-" if none), column, limit and flags. Settled
# means every series varied (max - min) by less than its limit over the last window,
# using only files written since the watcher started (.settle.start). Flag "mean": the
# means of the window's two halves differ by less than the limit instead (open-face
# flows, which swing with a plume every iteration). Flag "optional": a patch that may
# not exist after meshing; no file, or no rows for its patch, counts as settled
# ("absent"). Prints one line; returns 0 when settled. Also writes every series' state
# to .settle.status (watch shows it).
settle_check() {
    local window file patch col limit flags mean opt verdict label n=0 moving=0
    local first="" last="" rows=""
    window=$(awk '$1 == "window" { print $2 }' system/settle)
    while read -r file patch col limit flags; do
        case "$file" in "" | "#"* | window) continue ;; esac
        n=$((n + 1))
        mean=0; opt=0
        case " $flags " in *" mean "*) mean=1 ;; esac
        case " $flags " in *" optional "*) opt=1 ;; esac
        if [ ! -f "$file" ] && [ $opt = 1 ]; then
            verdict="absent - -"
        elif [ ! -f "$file" ] || [ ! "$file" -nt .settle.start ]; then
            verdict="moving - no-data"
        else
            verdict=$(awk -v p="$patch" -v c="$col" -v w="$window" -v lim="$limit" \
                          -v mean=$mean -v opt=$opt '
                /^#/ { next }
                p != "-" && $2 != p { next }
                { t[++k] = $1; v[k] = $c }
                END {
                    if (k == 0) { print (opt ? "absent - -" : "moving - no-rows"); exit }
                    if (t[1] > t[k] - w) { print "moving", t[k], "short"; exit }
                    lo = hi = v[k]; s1 = s2 = n1 = n2 = 0
                    for (i = k; i >= 1 && t[i] > t[k] - w; i--) {
                        if (v[i] < lo) lo = v[i]
                        if (v[i] > hi) hi = v[i]
                        if (t[i] > t[k] - w / 2) { s2 += v[i]; n2++ } else { s1 += v[i]; n1++ }
                    }
                    d = hi - lo
                    if (mean) { d = (n1 && n2) ? s2 / n2 - s1 / n1 : hi - lo; if (d < 0) d = -d }
                    printf "%s %s %.3g\n", (d < lim ? "settled" : "moving"), t[k], d
                }' "$file")
        fi
        set -- $verdict
        [ "$2" != - ] && last=$2
        label=$(echo "$file" | cut -d/ -f3)
        [ "$patch" != - ] && label="$label $patch"
        [ $mean = 1 ] && label="$label (mean)"
        rows="$rows$(printf '%-28s %-8s %10s %10s' "$label" "$1" "$3" "$limit")"$'\n'
        if [ "$1" = moving ]; then
            moving=$((moving + 1))
            [ -z "$first" ] && first="$label varied $3 (limit $limit)"
        fi
    done < system/settle
    { echo "$(date +%T) iteration ${last:-?}, window $window iterations"
      printf '%s' "$rows"; } > .settle.status.tmp && mv .settle.status.tmp .settle.status
    if [ "$moving" -eq 0 ]; then
        echo "iteration $last: all $n watched outputs settled"
        return 0
    fi
    echo "iteration ${last:-?}: $moving of $n still moving, e.g. $first"
    return 1
}

# Runs beside a job started by 'run' (in the case folder) until the job ends: checks
# every SETTLE_EVERY seconds, and once settled asks the solver to write and stop
# (controlDict is re-read while it runs). Allrun puts stopAt back to endTime.
settle_watch() {
    local out
    touch .settle.start
    while sleep "${SETTLE_EVERY:-10}"; do
        is_running || { echo "$(date +%T) job ended" >> settle.log; return 0; }
        if out=$(settle_check); then
            perl -pi -e 's/^(\s*stopAt\s+)\w+;/${1}writeNow;/' system/controlDict
            echo "$(date +%T) $out: stopAt writeNow" >> settle.log
            echo "foam-remote: $out; asked the solver to write and stop" >> log.remote
            return 0
        fi
        echo "$(date +%T) $out" >> settle.log
    done
}

# Try a quick parallel command (it starts MPI, checks the mesh, exits) under each
# candidate Open MPI setting, 20 s each, in a decomposed case. Runs inside bash with
# OpenFOAM loaded. On the Mac, parallel solvers hung in MPI start-up at 0 % CPU: the
# macOS firewall (on) blocked connections to Open MPI's launcher, prterun, from the
# solver processes, with every setting tried, loopback ones included (forcing PMIx to
# lo0 stopped its listener starting at all). Fixed by firewall exceptions for prterun
# and prted (CLAUDE.md). The header shows the firewall state.
MPI_SETTINGS=(
    ""
    "OMPI_MCA_btl=self,sm"
    "PMIX_MCA_gds=hash"
)
mpi_try() {
    local n=$1 setting pid i verdict over=""
    mpirun --version 2>&1 | grep -q "Open MPI" && over=--oversubscribe
    echo "mpirun: $(command -v mpirun); $n processes"
    echo "TMPDIR: ${TMPDIR:-unset} (${#TMPDIR} characters); hostname: $(hostname)"
    [ -x /usr/libexec/ApplicationFirewall/socketfilterfw ] && echo "firewall:" \
        "$(/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate 2>&1)" \
        "$(/usr/libexec/ApplicationFirewall/socketfilterfw --getstealthmode 2>&1)"
    command -v ifconfig > /dev/null && echo "interfaces up: $(ifconfig -lu 2>/dev/null)"
    for setting in "${MPI_SETTINGS[@]}"; do
        ( [ -n "$setting" ] && export $setting
          exec mpirun $over -n "$n" checkMesh -parallel -allRegions -constant ) > mpitest.out 2>&1 &
        pid=$!
        for i in $(seq 20); do kill -0 "$pid" 2> /dev/null || break; sleep 1; done
        if kill -0 "$pid" 2> /dev/null; then
            killtree "$pid"; pkill -f "checkMesh -parallel -allRegions -constant" 2> /dev/null; sleep 1
            verdict="HANGS (stopped after 20 s)"
        elif grep -q "dummy Pstream" mpitest.out; then
            verdict="FAILS: dummy Pstream loaded"
        elif wait "$pid"; then
            verdict="OK in ${i} s"
        else
            verdict="FAILS"
        fi
        printf '%-26s %s\n' "$verdict" "${setting:-(Open MPI defaults)}"
        if [ "$verdict" = FAILS ]; then  # what it said, first few lines
            grep -v -e '^[[:space:]]*$' -e '^-*$' mpitest.out | head -n 8 | cut -c1-110 | sed 's/^/      | /'
            [ -s mpitest.out ] || echo "      | (no output)"
        fi
    done
    rm -f mpitest.out
}

# --- watch: a dashboard redrawn in place every WATCH_EVERY s (default 0.5); bash + awk ---
mtime() { stat -c %Y "$1" 2> /dev/null || stat -f %m "$1" 2> /dev/null; }
hms() { printf '%d:%02d:%02d' $(($1 / 3600)) $(($1 % 3600 / 60)) $(($1 % 60)); }
DASH_LINES=10  # height of the log panel shown during non-solver steps

# The solver part of the frame, from the tail of its log (a long run's log can be GBs).
# Prints nothing until the first 'Time =' line, so the caller shows the log panel.
dash_solver() {  # <log> <endTime> <"region target ...": residualControl; region - if none>
    local settle=0
    [ -f system/settle ] && settle=1
    tail -n 4000 "$1" | tr -d '\r' | awk -v endt="$2" -v targets="$3" -v settle=$settle '
        function hms(s) { s = int(s); return sprintf("%d:%02d:%02d", s / 3600, (s % 3600) / 60, s % 60) }
        BEGIN { ntg = split(targets, a, " "); for (i = 1; i < ntg; i += 2) tgt[a[i]] = a[i + 1] }
        /^Time = / { t = $3; seen = 1; next }
        !seen { next }  # the tail starts mid-iteration: its region is unknown
        /^Solving for (fluid|solid) region / {
            reg = $NF
            if (!(reg in kind)) { regs[++nr] = reg; kind[reg] = $3 }
            next
        }
        /Solving for .*, Initial residual = / {
            if (reg == "") { reg = "-"; if (!(reg in kind)) { regs[++nr] = reg; kind[reg] = "" } }
            s = $0; sub(/.*Solving for /, "", s)
            f = s; sub(/,.*/, "", f)
            r = s; sub(/.*Initial residual = /, "", r); sub(/,.*/, "", r)
            n = s; sub(/.*No Iterations /, "", n)
            z = (n + 0 == 0 && r + 0 > 0)
            if (f ~ /^ILambda_/) {
                # fvDOM: one field per ray (ILambda_<ray>_<band>), 60 in a 3D case: one
                # column, the largest of the last sweep (ray 0 starts a sweep)
                if (!((reg, f) in rayseen)) { rayseen[reg, f] = 1; nray[reg]++ }
                first = (f ~ /^ILambda_0_/)
                f = "ILambda*"
                if (!(f in fcol)) { flds[++nf] = f; fcol[f] = 1 }
                if (first || !((reg, f) in res) || r + 0 > res[reg, f]) res[reg, f] = r + 0
                zero[reg, f] = first ? z : (zero[reg, f] || z)
                next
            }
            if (!(f in fcol)) { flds[++nf] = f; fcol[f] = 1 }
            res[reg, f] = r + 0; zero[reg, f] = z
            next
        }
        /^Min\/max T:/ { s = $0; sub(/^Min\/max T: */, "", s); split(s, a, " ");
                         tmin[reg] = a[1]; tmax[reg] = a[2]; hasT = 1; next }
        /^ExecutionTime = / {
            exline = $0
            # the rate by wall clock (ClockTime): ExecutionTime is CPU time, which stops
            # while the host sleeps (a rate 2x too high on 10 Dec 2026)
            w = ($5 == "ClockTime") ? $7 : $3
            if (seen) { if (!h0) { t0 = t; e0 = w; h0 = 1 } t1 = t; e1 = w }
            next
        }
        /^End$/ { ended = 1 }
        /FOAM FATAL/ { fatal = $0 }
        END {
            if (!seen) exit
            line = "Iteration " t
            if (endt + 0 > 0) {
                frac = t / endt; if (frac > 1) frac = 1
                bar = ""; w = 30
                for (i = 1; i <= w; i++) bar = bar (i <= int(frac * w + 0.5) ? "#" : ".")
                line = sprintf("Iteration %s / %s  [%s] %5.1f %%", t, endt, bar, 100 * frac)
            }
            if (e1 > e0 && t1 > t0) {
                rate = (t1 - t0) / (e1 - e0)
                line = line sprintf("   %.3g it/s", rate)
                if (endt + 0 > t && !ended) line = line "   to endTime " hms((endt - t) / rate)
            }
            print line
            print ""
            hdr = sprintf("%-16s %-5s %8s", "region", "", ntg ? "target" : "")
            for (j = 1; j <= nf; j++) hdr = hdr sprintf(" %9s", substr(flds[j], 1, 9))
            if (hasT) hdr = hdr sprintf(" %8s %8s", "T min K", "T max K")
            print hdr
            for (i = 1; i <= nr; i++) {
                g = regs[i]; tg = (g in tgt) ? tgt[g] : ""
                row = sprintf("%-16s %-5s %8s", substr(g, 1, 16), kind[g], tg)
                for (j = 1; j <= nf; j++) {
                    f = flds[j]
                    if ((g, f) in res) {
                        m = " "
                        if (tg != "" && res[g, f] <= tg + 0) { m = "+"; plus = 1 }
                        if (zero[g, f]) { m = "*"; star = 1 }
                        row = row sprintf(" %8.2e%s", res[g, f], m)
                    } else row = row sprintf(" %9s", "-")
                }
                if (hasT) row = row ((g in tmin) ? sprintf(" %8.2f %8.2f", tmin[g], tmax[g]) : sprintf(" %8s %8s", "-", "-"))
                print row
            }
            print "latest initial residuals" (plus ? "; + = at or below the residualControl target" : "") \
                (star ? "; * = solver did 0 iterations" : "")
            rays = ""
            for (i = 1; i <= nr; i++) if (regs[i] in nray) rays = rays (rays == "" ? "" : ", ") nray[regs[i]] " in " regs[i]
            if (rays != "") print "ILambda* = the largest over the radiation rays (" rays ")"
            if (ntg) print "(residualControl does not stop these runs; " \
                (settle ? "the settle check below does)" : "they run to endTime)")
            print ""
            if (exline != "") print exline
            if (ended) print "solver finished (End)"
            if (fatal != "") print "!! " fatal
        }'
}

dash_frame() {  # <running 0/1>
    local latest app endt nproc state age body f r v targets=""
    latest=$(ls -t log.* 2> /dev/null | grep -v '^log.remote$' | head -1)
    [ -z "$latest" ] && [ -f log.remote ] && latest=log.remote
    app=$(awk '$1 == "application" { sub(/;.*/, "", $2); print $2; exit }' system/controlDict 2> /dev/null)
    endt=$(awk '$1 == "endTime" { sub(/;.*/, "", $2); print $2; exit }' system/controlDict 2> /dev/null)
    nproc=$(ls -d processor[0-9]* 2> /dev/null | wc -l | tr -d ' ')
    state="finished"
    if [ "$1" = 1 ]; then
        state="running"
        [ -f .remote.pid ] && state="running $(hms $(($(date +%s) - $(mtime .remote.pid))))"
    fi
    printf '%s   %s   %s%s\n' "$name" "${app:-?}" "$state" \
        "$([ "${nproc:-0}" -gt 0 ] && echo "   $nproc processes")"
    if [ -z "$latest" ]; then
        echo "step: (no log yet)"
        return
    fi
    age=$(($(date +%s) - $(mtime "$latest")))
    echo "step: $latest   (written ${age} s ago)"
    echo
    body=""
    # residualControl targets per region (foamtools writes only 'default')
    for f in system/fvSolution system/*/fvSolution; do
        [ -f "$f" ] || continue
        r=${f#system/}; r=${r%fvSolution}; r=${r%/}; [ -z "$r" ] && r=-
        v=$(awk '/residualControl/ { b = 1 }
                 b && $1 == "default" { sub(/;.*/, "", $2); print $2; exit }
                 b && /}/ { exit }' "$f")
        [ -n "$v" ] && targets="$targets $r $v"
    done
    case "$latest" in log."$app"*) [ -n "$app" ] && body=$(dash_solver "$latest" "$endt" "$targets") ;; esac
    if [ -n "$body" ]; then
        printf '%s\n' "$body"
    else
        echo "--- $latest, last $DASH_LINES lines ---"
        tail -n "$DASH_LINES" "$latest" | tr -d '\r' | expand \
            | awk -v n="$DASH_LINES" '{ print } END { for (i = NR; i < n; i++) print "" }'
    fi
    # stop_when_settled: every watched output's state when the settle watcher last checked
    if [ -f .settle.status ]; then
        echo
        echo "settle: the run stops once every output varies less than its limit over the window"
        echo "checked $(head -n 1 .settle.status)"
        printf '%-28s %-8s %10s %10s\n' output state varied limit
        # Moving rows first: the dashboard is cut to the window, and an enclosure has
        # ~60 series (one run went on to endTime held by a row below the screen's edge).
        # Absent optional series (patches with no faces) on one line.
        tail -n +2 .settle.status | awk '
            $(NF - 2) == "moving" { print; next }
            $(NF - 2) == "absent" { absent++; next }
            { rest = rest $0 "\n" }
            END {
                printf "%s", rest
                if (absent) printf "(%d absent: optional outputs with no faces, settled)\n", absent
            }'
    elif [ -f settle.log ]; then
        echo
        echo "settle: $(tail -n 1 settle.log)"
    fi
}

dashboard() {
    local running size rows cols frame
    trap 'printf "\033[?25h\n(stopped watching; the job carries on)\n"; exit 0' INT TERM HUP
    printf '\033[?25l\033[2J'
    while :; do
        running=0
        is_running && running=1
        size=$(stty size < /dev/tty 2> /dev/null)
        rows=${size% *}; cols=${size#* }
        [ "${rows:-0}" -gt 5 ] 2> /dev/null || rows=50
        [ "${cols:-0}" -gt 20 ] 2> /dev/null || cols=100
        # Cut to the window so nothing wraps or scrolls; \033[K clears each line's old end.
        frame=$(dash_frame "$running" | head -n $((rows - 1)) | cut -c1-$((cols - 1)) \
            | awk '{ printf "%s\033[K\n", $0 }')
        printf '\033[H%s\n\033[J' "$frame"
        if [ "$running" = 0 ]; then
            printf '\033[?25h'
            echo "=== job finished ==="
            tail -n 3 log.remote 2> /dev/null
            return 0
        fi
        sleep "${WATCH_EVERY:-0.5}"
    done
}

case "$action" in
    run)
        need_case
        if is_running; then
            echo "Already running (pid $(cat .remote.pid)). Use 'stop' first."
            exit 1
        fi
        if queue_running; then
            echo "A queue is running in $name (pid $(cat .queue.pid)). Use 'stop' first."
            exit 1
        fi
        case "$name" in */*)
            if alive "$CASES/${name%%/*}/.queue.pid"; then
                echo "${name%%/*}'s queue is running and will run $name: stop it first."
                exit 1
            fi ;;
        esac
        if [ "$cmd" = ./Allrun ] && [ ! -f Allrun ]; then
            echo "No Allrun in $CASES/$name. A study? Run it by its local folder:"
            echo "  foamtools run <path to the study folder>"
            exit 1
        fi
        # Only when no command was given: '--command ./Allrun' reuses the old steps.
        if [ -z "${3:-}" ] && [ -n "$(stale_log)" ]; then
            echo "$name holds an earlier run ($(stale_log)): Allrun would skip its steps and"
            echo "leave the old results. Start from scratch:  foamtools run <case> --clean"
            echo "(or reuse the finished steps:  --command ./Allrun)"
            exit 1
        fi
        need_env
        start_job
        echo "Started: $cmd"
        echo "Case:    $CASES/$name   (pid $job_pid, output in log.remote)"
        if [ -f system/settle ]; then
            echo "Stops once its outputs settle (progress: settled $name, or settle.log)"
        fi
        ;;

    queue)  # <study> [--clean] <case>...: one after another, in the background
        need_case
        shift 2
        clean=""
        [ "${1:-}" = --clean ] && { clean=--clean; shift; }
        [ $# -gt 0 ] || { echo "queue: name the cases to run"; exit 1; }
        if queue_running; then
            echo "A queue is already running in $name (pid $(cat .queue.pid)). Use 'stop' first."
            exit 1
        fi
        for c in "$@"; do
            case "$c" in "" | .* | */* | -*) echo "Bad case name '$c'"; exit 1 ;; esac
            [ -d "$c" ] || { echo "No case '$c' in $CASES/$name"; exit 1; }
            ( cd "$c" && ! is_running ) || { echo "$c is running; stop it first."; exit 1; }
            old=$(cd "$c" && stale_log)
            if [ -z "$clean" ] && [ -n "$old" ]; then
                echo "$c holds an earlier run ($old): Allrun would skip its steps and leave"
                echo "the old results. Start from scratch:  foamtools run <study> --clean"
                exit 1
            fi
        done
        need_env
        : > queue.log
        rm -f .queue.stop
        wake_up
        nohup $AWAKE "$BASH" "$SELF" queue-run "$name" $clean "$@" >> queue.log 2>&1 < /dev/null &
        write_pid .queue.pid $!
        echo "Queued $# cases in $CASES/$name (pid $!, progress in queue.log):"
        printf '  %s\n' "$@"
        ;;

    queue-run)  # internal: started by queue
        need_case
        study=$name
        shift 2
        cmd=./Allrun
        [ "${1:-}" = --clean ] && { cmd="./Allclean && ./Allrun"; shift; }
        for c in "$@"; do
            [ -f "${CASES:?}/${study:?}/.queue.stop" ] && break  # 'stop' was asked
            cd "${CASES:?}/${study:?}/$c" || continue
            name="$study/$c"
            if is_running; then  # started by hand meanwhile: leave it alone
                echo "$(date +%T) skip $c: already running"
                continue
            fi
            echo "$(date +%T) start $c"
            start_job
            wait "$job_pid"
            echo "$(date +%T) done $c: $(grep -v '^foam-remote:' log.remote | tail -n 1)"
        done
        echo "$(date +%T) queue finished"
        rm -f "${CASES:?}/${study:?}/.queue.pid" "${CASES:?}/${study:?}/.queue.pid.start"
        ;;

    status)
        need_case
        if [ -f queue.log ]; then
            if queue_running; then echo "QUEUE RUNNING (pid $(cat .queue.pid))"; else echo "QUEUE NOT RUNNING"; fi
            echo "--- queue.log ---"
            tail -n 15 queue.log
            current=$(queue_current)
            [ -n "$current" ] && [ -d "$current" ] && cd "$current" && echo "=== $current ==="
        fi
        if is_running; then echo "RUNNING (pid $(cat .remote.pid))"; else echo "NOT RUNNING"; fi
        latest=$(ls -t log.* 2> /dev/null | head -1)
        if [ -n "$latest" ]; then
            echo "--- $latest ---"
            tail -n 15 "$latest"
        fi
        [ -f settle.log ] && echo "--- settle.log ---" && tail -n 1 settle.log
        echo "---"
        if [ "$(uname)" = Darwin ]; then top -l 1 | grep PhysMem; else free -h | head -n 2; fi
        ;;

    watch)
        need_case
        # A study run by 'queue': watch each case in turn while the queue runs.
        if [ -f queue.log ]; then
            study=$name
            trap 'printf "\033[?25h\n(stopped watching; the queue carries on)\n"; exit 0' INT TERM HUP
            while :; do
                current=$(queue_current)
                if [ -n "$current" ] && [ -d "$CASES/$study/$current" ]; then
                    if [ "$cmd" = log ]; then
                        "$BASH" "$SELF" watch "$study/$current" log
                    else
                        ( cd "$CASES/$study/$current" && name="$study/$current" && dashboard )
                    fi
                fi
                # the next case starts as soon as this one ends; give the queue a moment
                for i in 1 2 3; do
                    [ "$(queue_current)" != "$current" ] && break
                    sleep 1
                done
                [ "$(queue_current)" != "$current" ] && continue
                queue_running || break
            done
            echo "=== queue ==="
            tail -n 4 queue.log
            exit 0
        fi
        # Ctrl+C stops watching only: the job was started under nohup in another session.
        if [ "$cmd" != log ]; then dashboard; exit 0; fi
        # 'watch <case> log': the raw stream. Follow the newest log.* (Allrun writes one
        # per step: blockMesh, snappyHexMesh, the solver...), switching as each step
        # starts, until the job ends.
        current="" ; tpid=""
        stop_tail() { [ -n "$tpid" ] && killtree "$tpid"; tpid=""; }
        trap 'stop_tail; echo; echo "(stopped watching; the job carries on)"; exit 0' INT TERM HUP
        while :; do
            latest=$(ls -t log.* 2> /dev/null | grep -v '^log.remote$' | head -1)
            [ -z "$latest" ] && [ -f log.remote ] && latest=log.remote
            if [ -n "$latest" ] && [ "$latest" != "$current" ]; then
                stop_tail
                echo "=== $latest ==="
                tail -n 20 -f "$latest" &
                tpid=$!
                current=$latest
            fi
            if ! is_running; then
                sleep 1
                stop_tail
                echo "=== job finished ==="
                tail -n 3 log.remote 2> /dev/null
                exit 0
            fi
            sleep 2
        done
        ;;

    frame)  # one dashboard frame, plain text, for a program (the SOLIDWORKS add-in's Watch)
        need_case
        # '@<key> <value>' lines first, then a blank line, then the frame as 'watch' draws it.
        if [ -f queue.log ]; then
            qstate=ended
            queue_running && qstate=running
            echo "@queue $(awk '$2 == "start"' queue.log | wc -l | tr -d ' ') $qstate"
            current=$(queue_current)
            if [ -z "$current" ] || [ ! -d "$current" ]; then
                if [ "$qstate" = running ]; then echo "@state starting"; else echo "@state none"; fi
                echo
                echo "--- queue.log ---"
                tail -n 10 queue.log
                exit 0
            fi
            study=$name
            cd "$current" || exit 1
            name="$study/$current"
        fi
        running=0
        is_running && running=1
        if [ "$running" = 1 ]; then state=running
        elif [ -f log.remote ]; then state=ended
        else state=none; fi
        echo "@state $state"
        echo "@case ${name##*/}"
        body=$(dash_frame "$running" | expand)
        printf '%s\n' "$body" | awk '/^Iteration / {
            if ($3 == "/") print "@iteration " $2 " " $4; else print "@iteration " $2; exit }'
        [ -f .settle.status ] && tail -n +2 .settle.status \
            | awk '{ n++ } $(NF - 2) == "moving" { m++ } END { print "@settle " m + 0 " " n + 0 }'
        echo
        printf '%s\n' "$body"
        if [ "$running" = 0 ] && [ -f log.remote ]; then
            echo
            echo "--- log.remote, last 3 lines ---"
            tail -n 3 log.remote
        fi
        ;;

    settled)
        need_case
        [ -f system/settle ] || { echo "Not built with stop_when_settled."; exit 1; }
        [ -f .settle.start ] || touch -t 197001010000 .settle.start
        settle_check
        ;;

    job)  # internal: started by run, in the background
        need_case
        mountfoam
        # Start bash first, then load OpenFOAM inside it: the environment's
        # DYLD_LIBRARY_PATH includes the app's env/lib, whose libiconv crashes Homebrew
        # bash at startup ("Symbol not found: _iconv").
        export -f mpi_path
        exec "$BASH" -c "source \"$FOAM_ENV\" > /dev/null && mpi_path && $cmd"
        ;;

    mpitest)
        need_case
        if ! ls -d processor* > /dev/null 2>&1; then
            echo "No processor* folders: run the case once (Allrun decomposes it) first."
            exit 1
        fi
        is_running && { echo "The case is running; stop it first."; exit 1; }
        mountfoam
        export -f mpi_path mpi_try killtree
        exec "$BASH" -c "$(declare -p MPI_SETTINGS); source \"$FOAM_ENV\" > /dev/null && mpi_path && mpi_try $(ls -d processor* | wc -l | tr -d ' ')"
        ;;

    settle-watch)  # internal: started by run
        need_case
        settle_watch
        ;;

    stop)
        need_case
        if queue_running; then
            touch .queue.stop  # first: the queue must not start another case
            killtree "$(cat .queue.pid)"
            current=$(queue_current)
            [ -n "$current" ] && [ -d "$current" ] && (cd "$current" && stop_watcher)
            echo "Stopped the queue (and its current case)."
            echo "$(date +%T) stopped" >> queue.log
            rm -f .queue.pid .queue.pid.start
            exit 0
        fi
        if is_running; then
            killtree "$(cat .remote.pid)"
            echo "Stopped."
        else
            echo "Not running."
        fi
        stop_watcher
        rm -f .remote.pid .remote.pid.start
        ;;

    pack)
        need_case
        # With '-' the archive goes to stdout, so every message goes to stderr.
        out=1; [ "$cmd" = - ] && out=2
        busy=""
        { queue_running || is_running; } && busy=1
        [ -n "$busy" ] && echo "Note: job still running - packing its current state." >&$out
        # Allrun reconstructs a finished parallel run itself; this catches one that was
        # stopped or is still going. Multi-region cases (regionProperties) need -allRegions.
        # A study: each of its cases.
        for d in . */; do
            [ -d "$d/processor0" ] || continue
            echo "Reconstructing parallel results in $name/${d%/}..." >&$out
            regions=""
            [ -f "$d/constant/regionProperties" ] && regions=-allRegions
            ( loadfoam > /dev/null && cd "$d" && reconstructPar $regions -newTimes \
                > log.reconstructPar.remote 2>&1 ) \
                || echo "reconstructPar failed - see log.reconstructPar.remote" >&$out
        done
        cd "$CASES" || exit 1
        # pid files name processes on this host only: never ship them
        excl=(--exclude 'processor*' --exclude '.remote.pid*' --exclude '.queue.pid*'
              --exclude '.settle.pid*')
        if [ "$cmd" = - ]; then
            tar -czf - "${excl[@]}" "$name"
            rc=$?
            [ "$rc" = 1 ] && [ -n "$busy" ] && rc=0  # files changed while read: still good
            exit "$rc"
        fi
        tar -czf "$name-results.tgz" "${excl[@]}" "$name"
        echo "Packed $CASES/$name-results.tgz ($(du -h "$name-results.tgz" | cut -f1))"
        ;;

    unpack)  # a case or study pushed as tar.gz on stdin
        # Replaces the folder: unpacking over an earlier run left its logs, so Allrun's
        # runApplication skipped every step and the old results came back as new. The
        # old folder is kept as <name>.previous (replacing an older one), as pull does.
        case "$name" in "" | .* | */* | /*) echo "Bad case name '$name'"; exit 1 ;; esac
        mkdir -p "$CASES" && cd "$CASES" || exit 1
        busy=""
        for d in "$name" "$name"/*/; do  # the case, or the study and each of its cases
            [ -d "$d" ] || continue
            if (cd "$d" && { is_running || queue_running; }); then busy=${d%/}; break; fi
        done
        if [ -n "$busy" ]; then
            cat > /dev/null
            echo "$busy is running; stop it first."
            exit 1
        fi
        staging=".$name.pushing"
        rm -rf "${CASES:?}/${staging:?}"
        mkdir "$staging" || exit 1
        if ! tar -xzf - -C "$staging" || [ ! -d "$staging/$name" ]; then
            rm -rf "${CASES:?}/${staging:?}"
            echo "The archive held no folder '$name'"
            exit 1
        fi
        if [ -d "$name" ]; then
            rm -rf "${CASES:?}/${name:?}.previous"
            mv "$name" "$name.previous" || exit 1
            echo "Kept the old $CASES/$name as $name.previous"
        fi
        mv "$staging/$name" "$name" && rm -rf "${CASES:?}/${staging:?}"
        echo "Unpacked $CASES/$name"
        ;;

    list)
        ls -1 "$CASES" 2> /dev/null | grep -v -e '-results.tgz$' -e '\.previous$' || true
        ;;

    cat)  # <case> [file [lines|all]]: the case's files, or one of them; reads only
        need_case
        f="${3:-}"
        if [ -z "$f" ]; then
            find . -name 'processor*' -prune -o -type f -print | sed 's|^\./||' | LC_ALL=C sort
            n=$(ls -d processor* 2> /dev/null | wc -l | tr -d ' ')
            [ "$n" -gt 0 ] && echo "($n processor folders, not listed)"
            exit 0
        fi
        case "/$f/" in
            //* | */../*) echo "Bad file name '$f': give a file inside the case"; exit 1 ;;
        esac
        if [ ! -f "$f" ]; then
            echo "No file '$f' in $CASES/$name"
            exit 2
        fi
        if [ -s "$f" ] && ! grep -Iq '' -- "$f"; then
            echo "$f: a binary file ($(wc -c < "$f" | tr -d ' ') bytes)"
            exit 1
        fi
        lines="${4:-}"
        size=$(wc -c < "$f" | tr -d ' ')
        if [ -z "$lines" ] && [ "$size" -gt 1048576 ]; then
            echo "($f is $((size / 1048576)) MB: its last 200 lines; --tail N for more, --all for all)" >&2
            lines=200
        fi
        case "$lines" in
            "" | all) cat -- "$f" ;;
            *[!0-9]*) echo "Bad line count '$lines'"; exit 1 ;;
            *) tail -n "$lines" -- "$f" ;;
        esac
        ;;

    shell)
        mkdir -p "$CASES" && cd "$CASES"
        mountfoam
        # Load OpenFOAM inside the new bash, not before it (see 'job'): an rc file.
        export -f mpi_path
        rc="$HOME/.foam-shellrc"
        printf '%s\n' "source \"$FOAM_ENV\" > /dev/null; mpi_path" \
            'echo "OpenFOAM $WM_PROJECT_VERSION loaded ($BASH) - type exit to leave."' > "$rc"
        "$BASH" --rcfile "$rc" -i
        exit 0
        ;;

    *)
        usage
        ;;
esac
