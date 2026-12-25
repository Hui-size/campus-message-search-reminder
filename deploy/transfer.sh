#!/bin/sh
# Run only through the maintenance profile. Never import into a live deployment.
set -eu
umask 077
cd /backup
sql() {
    mysql --default-character-set=utf8mb4 -h mysql -u "$MYSQL_USER" "$MYSQL_DATABASE" "$@"
}
case "$1" in
    backup)
        test ! -e SHA256SUMS
        mysqldump -h mysql -u "$MYSQL_USER" --default-character-set=utf8mb4 \
            --single-transaction --no-tablespaces --set-gtid-purged=OFF \
            --no-create-info --skip-add-drop-table --skip-add-locks --skip-triggers \
            --hex-blob --complete-insert "$MYSQL_DATABASE" > data.sql
        tar -czf attachments.tar.gz -C /storage .
        sha256sum data.sql attachments.tar.gz > SHA256SUMS
        ;;
    restore)
        sha256sum -c SHA256SUMS
        tar -tzf attachments.tar.gz >/dev/null
        test -z "$(find /storage -mindepth 1 -print -quit)"
        tables=$(sql -BN -e "SHOW TABLES")
        test -n "$tables"
        for table in $tables; do
            row=$(sql -BN -e "SELECT 1 FROM \`$table\` LIMIT 1")
            test -z "$row" || { echo "Non-empty table: $table" >&2; exit 1; }
        done
        sql < data.sql
        tar -xzf attachments.tar.gz -C /storage
        chown -R 10001:10001 /storage
        ;;
    *) exit 2 ;;
esac
