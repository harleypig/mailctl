# A throwaway mail server for mailctl's container test tier
# (tests/container/): Dovecot + Pigeonhole for IMAP and ManageSieve, and
# Postfix for submission, delivering into that Dovecot (#530). Built from
# Debian's own packages rather than the dovecot/docker image, whose
# packaging is CC BY-NC-SA 4.0 (#49).
#
# Debian trixie is the release that ships Dovecot 2.4 with Pigeonhole
# (2.4.1 at the time of writing); MXroute is migrating its fleet from 2.3 to
# 2.4, so 2.4 is the side worth testing against. Postfix is trixie's 3.10.
#
# The digest pins the exact base; bump tag and digest together,
# deliberately. The packages are the release's own and are not pinned: a
# Debian point release removes the old versions from the mirror, which would
# break the build rather than hold it still.
FROM debian:13.8-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

# "No configuration" keeps Debian's installer from writing a main.cf: the
# image ships its own (postfix-main.cf), so none of the installer's
# defaults is left in it. Postfix's private directory is made here, not
# at its first start, because Dovecot puts its two sockets for Postfix in
# it and the two start together.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# hadolint ignore=DL3008
RUN echo 'postfix postfix/main_mailer_type select No configuration' \
        | debconf-set-selections \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        dovecot-core dovecot-imapd dovecot-lmtpd dovecot-sieve \
        dovecot-managesieved openssl postfix postfix-pcre \
    && rm -rf /var/lib/apt/lists/* \
    && rm -rf /etc/dovecot/conf.d /etc/dovecot/private \
    && groupadd --gid 5000 vmail \
    && useradd --uid 5000 --gid vmail --home-dir /srv/vmail --no-create-home \
        --shell /usr/sbin/nologin vmail \
    && install -d -o vmail -g vmail -m 0700 /srv/vmail \
    && install -d -o postfix -g root -m 0700 /var/spool/postfix/private

COPY dovecot.conf /etc/dovecot/dovecot.conf
COPY postfix-main.cf /etc/postfix/main.cf
COPY postfix-master.cf /etc/postfix/master.cf
COPY sender-login.pcre /etc/postfix/sender-login.pcre
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY postlogin.sh /usr/local/bin/postlogin.sh

EXPOSE 143 465 587 993 4190

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
