# Sourced at the top of superpair's .bashrc, including for non-interactive SSH.
[[ "${BASH_SOURCE[0]}" != "$0" ]] || exit 64
case ":$PATH:" in
    *":$HOME/.cargo/bin:"*) ;;
    *) export PATH="$HOME/.cargo/bin:$PATH" ;;
esac
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
if [[ -x "$HOME/.local/bin/fnm" ]]; then
    eval "$("$HOME/.local/bin/fnm" env --shell bash)"
    # Switching to or from the system Node invalidates Bash's cached paths.
    fnm() { "$HOME/.local/bin/fnm" "$@" && hash -r; }
fi
