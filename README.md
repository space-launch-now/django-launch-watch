# django-launch-watch

A Django app that finds launch date changes and new launches from the news, social media and the
web, and reports each with its source link. A person decides. The app never writes a NET and never
creates a launch.

This is version 0.1.0, part 1: settings, types, tables and the pure rules (matching, precision,
comparison). Sources, readers and service functions come in the next part.

Supported: Python 3.13 and 3.14, Django 5.2.

## Settings

One dict, `LAUNCH_WATCH`. See `launch_watch/conf.py` for every key and default.

## Develop

    make test
    make lint

Licence: Apache-2.0.
