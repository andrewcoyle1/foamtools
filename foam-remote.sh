#!/bin/bash
# foam-remote.sh - lives on the Mac mini (~/foam-remote.sh).
# Called over SSH by foam.ps1 on the PC; can also be used directly on the Mac.
#
#   foam-remote.sh run    <case> ["command"]   start a job (default ./Allrun), survives disconnect
#   foam-remote.sh status <case>               running or not, tail of newest log, Mac memory
#   foam-remote.sh watch  <case> [log]          dashboard redrawn every 0.5 s until the job ends:
#                                               step, iteration, residuals, T range; log: raw log
#   foam-remote.sh settled <case>              has every watched output settled? (cases built
#                                               with stop_when_settled; run stops them itself)
#   foam-remote.sh mpitest <case>              which Open MPI settings let a parallel run start
#                                               (needs the case decomposed: processor*)
#   foam-remote.sh stop   <case>               kill the job and everything it started (incl. mpirun)
#   foam-remote.sh pack   <case>               reconstructPar if needed, tar results for pulling
#   foam-remote.sh list                        list cases in ~/cases
#   foam-remote.sh shell                       interactive bash with OpenFOAM loaded, in ~/cases

# Use Homebrew's bash (same one the 'of' alias uses), not macOS's old /bin/bash 3.2.
# SSH commands don't load ~/.zprofile, so Homebrew isn't on PATH - use the full path.
if [ -z "${FOAM_REEXEC:-}" ] && [ -x /opt/homebrew/bin/bash ] && [ "$BASH" != /opt/homebrew/bin/bash ]; then
    FOAM_REEXEC=1 exec /opt/homebrew/bin/bash "$0" "$@"
fi

CASES="${FOAM_CASES:-$HOME/cases}"
FOAM_ENV="${FOAM_ENV:-$HOME/of-esi-env.sh}"
FOAM_VOL="${FOAM_VOL:-/Volumes/OpenFOAM-v2512}"
FOAM_DMG="/Applications/OpenFOAM-v2512.app/Contents/Resources/OpenFOAM-v2512.dmg"
export BASH_SILENCE_DEPRECATION_WARNING=1

action="${1:-}"
name="${2:-}"
cmd="${3:-./Allrun}"

usage() { sed -n '2,16p' "$0"; exit 1; }

# The OpenFOAM disk image isn't mounted after a reboot or when nobody has opened the app.
mountfoam() {
    [ -f "$FOAM_VOL/etc/bashrc" ] && return 0
    echo "Mounting the OpenFOAM disk image..."
    hdiutil attach -quiet -noverify -nobrowse "$FOAM_DMG" 2> /dev/null
    if [ ! -f "$FOAM_VOL/etc/bashrc" ]; then
        echo "Could not mount $FOAM_DMG - on the Mac, run 'openfoam -version' once, then try again."
        exit 1
    fi
}

loadfoam() { mountfoam; source "$FOAM_ENV" > /dev/null; mpi_path; }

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

need_case() {
    if [ -z "$name" ] || [ ! -d "$CASES/$name" ]; then
        echo "No case '$name' in $CASES. Cases there:"
        ls -1 "$CASES" 2> /dev/null
        exit 1
    fi
    cd "$CASES/$name" || exit 1
}

is_running() { [ -f .remote.pid ] && kill -0 "$(cat .remote.pid)" 2> /dev/null; }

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
            if (!(f in fcol)) { flds[++nf] = f; fcol[f] = 1 }
            res[reg, f] = r + 0; zero[reg, f] = (n + 0 == 0 && r + 0 > 0)
            next
        }
        /^Min\/max T:/ { s = $0; sub(/^Min\/max T: */, "", s); split(s, a, " ");
                         tmin[reg] = a[1]; tmax[reg] = a[2]; hasT = 1; next }
        /^ExecutionTime = / {
            exline = $0
            if (seen) { if (!h0) { t0 = t; e0 = $3; h0 = 1 } t1 = t; e1 = $3 }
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
        tail -n +2 .settle.status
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
        mountfoam
        # Files copied from Windows lose the executable bit and may have CRLF endings
        for f in All*; do
            [ -f "$f" ] || continue
            tr -d '\r' < "$f" > "$f.tmp" && mv "$f.tmp" "$f"
            chmod +x "$f"
        done
        # caffeinate -i keeps the Mac awake until the job finishes. Appending (>>) so the
        # settle watcher's note isn't overwritten by the job's own output.
        : > log.remote
        nohup /usr/bin/caffeinate -i "$BASH" "$0" job "$name" "$cmd" \
            >> log.remote 2>&1 < /dev/null &
        echo $! > .remote.pid
        echo "Started: $cmd"
        echo "Case:    $CASES/$name   (pid $!, output in log.remote)"
        if [ -f system/settle ]; then
            rm -f settle.log .settle.status
            nohup "$BASH" "$0" settle-watch "$name" > /dev/null 2>&1 < /dev/null &
            echo "Stops once its outputs settle (progress: settled $name, or settle.log)"
        fi
        ;;

    status)
        need_case
        if is_running; then echo "RUNNING (pid $(cat .remote.pid))"; else echo "NOT RUNNING"; fi
        latest=$(ls -t log.* 2> /dev/null | head -1)
        if [ -n "$latest" ]; then
            echo "--- $latest ---"
            tail -n 15 "$latest"
        fi
        [ -f settle.log ] && echo "--- settle.log ---" && tail -n 1 settle.log
        echo "---"
        top -l 1 | grep PhysMem
        ;;

    watch)
        need_case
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
        if is_running; then
            killtree "$(cat .remote.pid)"
            echo "Stopped."
        else
            echo "Not running."
        fi
        rm -f .remote.pid
        ;;

    pack)
        need_case
        is_running && echo "Note: job still running - packing its current state."
        # Allrun reconstructs a finished parallel run itself; this catches one that was
        # stopped or is still going. Multi-region cases (regionProperties) need -allRegions.
        if [ -d processor0 ]; then
            echo "Reconstructing parallel results..."
            regions=""
            [ -f constant/regionProperties ] && regions=-allRegions
            loadfoam && reconstructPar $regions -newTimes > log.reconstructPar.remote 2>&1 \
                || echo "reconstructPar failed - see log.reconstructPar.remote"
        fi
        cd "$CASES" || exit 1
        tar -czf "$name-results.tgz" --exclude 'processor*' "$name"
        echo "Packed $CASES/$name-results.tgz ($(du -h "$name-results.tgz" | cut -f1))"
        ;;

    list)
        ls -1 "$CASES" 2> /dev/null | grep -v -- '-results.tgz$'
        ;;

    shell)
        mkdir -p "$CASES" && cd "$CASES"
        mountfoam
        # Load OpenFOAM inside the new bash, not before it (see 'job'): an rc file.
        export -f mpi_path
        rc="$HOME/.foam-shellrc"
        printf '%s\n' "source \"$FOAM_ENV\" > /dev/null; mpi_path" \
            'echo "OpenFOAM $WM_PROJECT_VERSION loaded ($BASH) - type exit to leave."' > "$rc"
        exec "$BASH" --rcfile "$rc" -i
        ;;

    *)
        usage
        ;;
esac
