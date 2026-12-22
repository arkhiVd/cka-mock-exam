# shellcheck shell=bash
# Source this file, then invoke _practice_observer_enable "$(trap -p DEBUG)"
# from the top-level interactive startup file. Bash hides DEBUG during source.

_practice_observer_install() {
    local directory="$HOME/.local/state/practice-observer"
    local declaration attributes

    declaration=$(declare -p PROMPT_COMMAND 2>/dev/null) || :
    attributes=${declaration#declare -}
    attributes=${attributes%% *}
    if [[ $attributes == *[Ar]* ]]; then
        return 0
    fi
    if ! (umask 077 && mkdir -p -- "$directory" &&
          [[ ! -L $directory && -O $directory ]] && chmod 700 -- "$directory"); then
        return 0
    fi
    _practice_observer_file=$(umask 077 && mktemp -- "$directory/bash.XXXXXXXX") || return 0
    _practice_observer_pid=$BASHPID
    _practice_observer_armed=
    _practice_observer_started=
    if [[ $attributes == *a* ]]; then
        PROMPT_COMMAND=(_practice_observer_finish "${PROMPT_COMMAND[@]}" _practice_observer_arm)
    else
        PROMPT_COMMAND=(_practice_observer_finish "${PROMPT_COMMAND:-}" _practice_observer_arm)
    fi
}

_practice_observer_begin() {
    [[ $_practice_observer_armed && $BASHPID == "$_practice_observer_pid" &&
       -z $2 && $1 != _practice_observer_finish && $1 != _practice_observer_arm ]] || return 0
    _practice_observer_armed=
    _practice_observer_started=$EPOCHREALTIME
    local command=$1 tool verb
    command=${command#"${command%%[!$' \t']*}"}
    tool=${command%%[$' \t\n']*}
    command=${command#"$tool"}
    command=${command#"${command%%[!$' \t']*}"}
    verb=${command%%[$' \t\n']*}
    case $tool in
        kubectl|k)
            case $verb in
                get|describe|apply|create|delete|edit|patch|logs|exec|explain|                config|rollout|scale|set|label|annotate|run|wait|top|auth|                drain|cordon|uncordon|taint|replace|diff|cp|port-forward)
                    _practice_observer_category="kubectl/$verb" ;;
                *) _practice_observer_category=kubectl/other ;;
            esac ;;
        helm)
            case $verb in
                list|install|upgrade|template|status) _practice_observer_category="helm/$verb" ;;
                *) _practice_observer_category=helm/other ;;
            esac ;;
        ssh) _practice_observer_category=ssh/connect ;;
        vi|vim|nano|emacs) _practice_observer_category=edit/file ;;
        kubeadm|kind|minikube) _practice_observer_category=cluster/setup ;;
        sudo|su) _practice_observer_category=privilege/sudo ;;
        *) _practice_observer_category=shell/other ;;
    esac
}

_practice_observer_finish() {
    local status=$? finished=$EPOCHREALTIME started=$_practice_observer_started elapsed
    _practice_observer_armed=
    _practice_observer_started=
    if [[ $started ]]; then
        elapsed=$(( (10#${finished%.*} - 10#${started%.*}) * 1000 +
                     (10#${finished#*.} - 10#${started#*.}) / 1000 ))
        (( elapsed >= 0 )) || elapsed=0
        printf '%s\t%s\t%s\t%s\n' "$started" "$elapsed" "$status" \
            "$_practice_observer_category" 2>/dev/null >> "$_practice_observer_file" || :
    fi
    return "$status"
}

_practice_observer_arm() {
    local status=$?
    _practice_observer_armed=1
    return "$status"
}

_practice_observer_enable() {
    [[ $- == *i* && ${BASH_VERSINFO[0]} -ge 5 &&
       -z ${1?Pass the caller DEBUG trap} && -z ${_practice_observer_file:-} ]] || return 0
    _practice_observer_install
    if [[ ${_practice_observer_file:-} ]]; then
        trap '_practice_observer_begin "$BASH_COMMAND" "${FUNCNAME[0]-}"' DEBUG
    fi
}
