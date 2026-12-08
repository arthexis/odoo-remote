#!/usr/bin/env bash
# Only the disposable hosted workflow may invoke this harness.
set -euo pipefail
network=${1:?CI network required}
database=${2:?CI database container required}
[[ ${GITHUB_ACTIONS:-} == true && $network == lifecycle-* && $database == "$network-db" ]]
volume="$network-legacy-data"
work=$(mktemp -d)
trap 'docker volume rm "$volume" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
docker volume create "$volume" >/dev/null
legacy="$GITHUB_WORKSPACE/tests/fixtures/legacy_addons"
current="$GITHUB_WORKSPACE/addons"
common=(--rm --network "$network" -e HOST=db -e USER=odoo -e PASSWORD=disposable_ci_only -v "$volume:/var/lib/odoo")
opts=(--db_host=db --db_user=odoo --db_password=disposable_ci_only --max-cron-threads=0 --without-demo=all)
run_odoo() {
    local addons=$1; shift
    docker run "${common[@]}" -v "$addons:/mnt/extra-addons:ro" odoo:16.0 odoo "$@" "${opts[@]}"
}
snapshot() {
    local addons=$1 phase=$2 db=$3
    docker run "${common[@]}" -i -v "$addons:/mnt/extra-addons:ro" -e CI_LEGACY_PHASE="$phase" \
        odoo:16.0 odoo shell -d "$db" --no-http "${opts[@]}" \
        < tools/legacy_orm_fixture.py | tee "$work/$phase.log"
    grep '^LEGACY_SNAPSHOT ' "$work/$phase.log" | sed 's/^LEGACY_SNAPSHOT //' > "$work/$phase.json"
    test -s "$work/$phase.json"
}
run_odoo "$legacy" -d lifecycle_legacy_ci -i legacy_lifecycle --stop-after-init --no-http
snapshot "$legacy" seed lifecycle_legacy_ci
# Offline backup: DB plus entire data volume; both stored outside the containers.
docker exec "$database" pg_dump -h 127.0.0.1 -U odoo -Fc lifecycle_legacy_ci > "$work/legacy.dump"
docker run --rm --user 0 -v "$volume:/data:ro" postgres:15-alpine tar -C /data -cf - . > "$work/legacy-data.tar"
test -s "$work/legacy.dump" && test -s "$work/legacy-data.tar"
sha256sum "$work/legacy.dump" "$work/legacy-data.tar" > "$work/backup.sha256"
docker run --rm --network "$network" -e PGPASSWORD=disposable_ci_only \
    -v "$GITHUB_WORKSPACE/tools:/ci-tools:ro" --entrypoint python3 \
    odoo:16.0 /ci-tools/rename_installed_fixture.py
run_odoo "$current" -d lifecycle_legacy_ci -u crm_lifecycle --stop-after-init --no-http
snapshot "$current" upgraded lifecycle_legacy_ci
cmp "$work/seed.json" "$work/upgraded.json"
# Restore into a distinct database with the old addon, from the verified backup.
sha256sum -c "$work/backup.sha256"
docker exec "$database" createdb -h 127.0.0.1 -U odoo lifecycle_legacy_restore_ci
docker exec -i "$database" pg_restore -h 127.0.0.1 -U odoo --exit-on-error -d lifecycle_legacy_restore_ci < "$work/legacy.dump"
docker run --rm --user 0 -i -v "$volume:/data" postgres:15-alpine sh -ec '
    mkdir /tmp/backup; tar -C /tmp/backup -xf -
    cp -a /tmp/backup/filestore/lifecycle_legacy_ci /data/filestore/lifecycle_legacy_restore_ci
' < "$work/legacy-data.tar"
snapshot "$legacy" restored lifecycle_legacy_restore_ci
cmp "$work/seed.json" "$work/restored.json"
echo CRM_LEGACY_UPGRADE_RESTORE_OK
