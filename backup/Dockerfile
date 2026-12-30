FROM alpine:3.20

RUN apk add --no-cache aws-cli tzdata postgresql16-client age python3

COPY backup.sh /usr/local/bin/backup.sh
COPY backup-init.sh /usr/local/bin/backup-init.sh
RUN chmod +x /usr/local/bin/backup.sh /usr/local/bin/backup-init.sh

CMD sh -c '/usr/local/bin/backup-init.sh; echo "${BACKUP_CRON:-0 3 * * *} /usr/local/bin/backup.sh" > /etc/crontabs/root && crond -f -l 2'
