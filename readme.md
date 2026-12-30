# MorphOvum Opsdroid Bot

For interacting with radio-player software [MorphOvum](https://github.com/dud1337/MorphOvum).

## Who can control the radio

The bot holds the radio's admin password, so list the people who may use it in the skill's configuration:

```yaml
skills:
  morphovum:
    # ...your existing settings
    allowed_users:
      - '@you:example.org'    # one account
      - '*:example.org'       # everyone on a server
      # - '*'                 # everyone in the rooms the bot is in
    # Optional. Only accept their commands in these rooms
    allowed_rooms:
      - '!roomid:example.org'
```

For a small community you trust, use `'*'`, and add `allowed_rooms` to limit it to certain rooms. Keep the quotes, since
YAML reads a bare `*` as something else.

Use full account ids, not display names, since anyone can change their display name. Without `allowed_users`, nobody can
control the radio. Everyone can still ask what is playing (`!s`, `currenttrack`, `currentplaylist`, `history` and `playlist ls`).

## WIP

Will generate usage readme soon™
