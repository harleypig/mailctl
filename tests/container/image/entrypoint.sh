#!/usr/bin/env bash
# Start Dovecot and Postfix once the test fixture has handed over the
# password.
#
# A fresh self-signed certificate is generated on every start, so no
# private key is ever baked into the image or written on the host; the
# fixture copies the certificate (never the key) out and trusts it through
# SSL_CERT_FILE. The SAN covers the name and address it connects to. IMAP,
# ManageSieve and submission all serve it.
#
# The password arrives as /etc/dovecot/secret.conf, written by the fixture
# through `docker exec` stdin, so it is never in the image, an environment
# variable, or an argument list. Neither server is started until it exists.
#
# ALIAS_SENDING_DOMAINS is the server's one setting (#530): the domains,
# space-separated, whose logins may send as any address on their own
# domain. It imitates MXroute's per-domain Alias Sending switch as MXroute
# documents it; whether the real server behaves so is not yet checked
# (#531). Every other login may send only as itself.
set -euo pipefail

install -d -m 0755 /etc/dovecot/tls

openssl req -x509 -newkey rsa:2048 -nodes -days 2 \
  -subj '/CN=localhost' \
  -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
  -keyout /etc/dovecot/tls/tls.key -out /etc/dovecot/tls/tls.crt \
  2>/dev/null

chmod 0600 /etc/dovecot/tls/tls.key

# ############################################################################
# Alias Sending: one restriction class per domain that has it on. A login on
# that domain (check_sasl_access) may send as any address on the same
# domain (the class's check_sender_access); anything else falls through to
# reject_sender_login_mismatch, so another domain is refused either way.
served=" $(postconf -h virtual_mailbox_domains) "
logins=/etc/postfix/alias-sending-logins.pcre
classes=()
n=0

read -ra domains <<< "${ALIAS_SENDING_DOMAINS:-}"

: > "$logins"

for domain in "${domains[@]}"; do
  if [[ $served != *" $domain "* ]]; then
    printf 'entrypoint: ALIAS_SENDING_DOMAINS names %s, which this server' \
      "$domain" >&2
    printf ' does not serve (%s)\n' "$served" >&2
    exit 1
  fi

  n=$((n + 1))
  pattern="/@${domain//./\\.}\$/"

  printf '%s\talias_sending_%d\n' "$pattern" "$n" >> "$logins"
  printf '%s\tOK\n' "$pattern" > "/etc/postfix/alias-sending-$n.pcre"
  postconf "alias_sending_$n = check_sender_access pcre:/etc/postfix/alias-sending-$n.pcre"
  classes+=("alias_sending_$n")
done

if ((n > 0)); then
  postconf "smtpd_restriction_classes = ${classes[*]}"
  postconf "smtpd_sender_restrictions = check_sasl_access pcre:$logins, reject_sender_login_mismatch"
fi

# ############################################################################
# Thirty seconds, in tenths: the fixture writes the file as soon as the
# container is running, so this only waits out a slow `docker exec`.
tries=300

while [[ ! -s /etc/dovecot/secret.conf ]]; do
  tries=$((tries - 1))

  if ((tries <= 0)); then
    echo "entrypoint: no /etc/dovecot/secret.conf after 30s" >&2
    exit 1
  fi

  sleep 0.1
done

# Both in the foreground of their own, logging to the container; the
# container ends when either one does.
dovecot -F &
postfix start-fg &

wait -n
