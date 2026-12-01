#!/bin/zsh
set -eu
cd -- "${0:A:h}"
umask 077
mkdir -p .local
read -rs 'secret?Paste the token from @BotFather and press Return (input is hidden): '
echo
if [[ ! "$secret" =~ '^[0-9]+:[A-Za-z0-9_-]+$' ]]; then
  echo 'Invalid token format.'
  exit 1
fi
tmp=$(mktemp .local/token.XXXXXX)
print -rn -- "$secret" > "$tmp"
mv -f "$tmp" .local/token
echo 'Token saved. The local worker will connect automatically.'
