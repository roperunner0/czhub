# czhub: one-line notice in interactive shells when app updates are waiting.
# Reads the newest report from the background checker or the user's last check.
case $- in *i*) ;; *) return 0 2>/dev/null || exit 0 ;; esac
_czhub_r=/var/lib/czhub/updates.json
_czhub_u="${XDG_CACHE_HOME:-$HOME/.cache}/czhub/updates.json"
[ -f "$_czhub_u" ] && { [ ! -f "$_czhub_r" ] || [ "$_czhub_u" -nt "$_czhub_r" ]; } && _czhub_r="$_czhub_u"
if [ -r "$_czhub_r" ]; then
    _czhub_n=$(sed -n 's/^ *"count": *\([0-9][0-9]*\).*/\1/p' "$_czhub_r" | head -n1)
    if [ -n "$_czhub_n" ] && [ "$_czhub_n" -gt 0 ] 2>/dev/null; then
        [ "$_czhub_n" -eq 1 ] && _czhub_s="update" || _czhub_s="updates"
        printf 'czhub: %s app %s available. Open czhub > Updates, or run: czhub updates\n' "$_czhub_n" "$_czhub_s"
    fi
fi
unset _czhub_r _czhub_u _czhub_n _czhub_s
