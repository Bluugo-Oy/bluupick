#!/bin/sh
# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
# Käynnistys: data-kansion omistus sovelluskäyttäjälle, sitten migraatiot, alustus, siivous ja gunicorn
# ilman root-oikeuksia. Jos setpriv puuttuu, ajetaan nykyisellä käyttäjällä.
set -e
if [ "$(id -u)" = "0" ] && id bepcis >/dev/null 2>&1; then
  mkdir -p "${BEPCIS_DATA:-/app/data}"
  chown -R bepcis:bepcis "${BEPCIS_DATA:-/app/data}"
  if command -v setpriv >/dev/null 2>&1; then
    exec setpriv --reuid=bepcis --regid=bepcis --init-groups "$0" "$@"
  fi
fi
python manage.py migrate --noinput
python manage.py bepcis_init
python manage.py bepcis_cleanup
python manage.py collectstatic --noinput -v 0
exec gunicorn bepcis.wsgi:application --bind 0.0.0.0:${BEPCIS_PORT:-8000} --workers 1 --threads 8 --timeout 180 --access-logfile -
