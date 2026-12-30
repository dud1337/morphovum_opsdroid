######################################################################
#   
#   MorphOvum Opsdroid
#   Interacting with MorphOvum api via Opsdroid
#   
######################################################################
from opsdroid.skill import Skill
from opsdroid.matchers import match_regex, match_crontab, match_event, match_always
from opsdroid.events import Message, Reaction, Image
from random import choice, randint
from asyncio import create_task, sleep, to_thread

import datetime
import json
import logging
import requests
import sched
from fnmatch import fnmatchcase
from hashlib import sha256

_LOGGER = logging.getLogger(__name__)

# Commands that only read what is playing. Everything else needs an allowed user
PUBLIC_COMMANDS = {
    'music_currenttrack', 'music_currentplaylist', 'music_history',
    'ambience_currenttrack', 'ambience_currentplaylist', 'ambience_history',
    'playlist_ls'
}

class MorphOvumSkill(Skill):
    def __init__(self, *args, **kwargs):
        super(MorphOvumSkill, self).__init__(*args, **kwargs)
        self.session = requests.Session()
        self.api_methods = None
        self.bot_was_last_message = False
        self.background_tasks = set()
        self.auth()


    ##################################################################
    #
    #   1. Avoid spamming
    #       The bot notifies if a stream is ongoing every hour
    #       if no one posts within that hour, it is superfluous;
    #       this functionality prevents that.
    #
    ##################################################################
    async def avoid_spam_send(self, msg):
        if not self.bot_was_last_message:
            await self.opsdroid.send(
                Message(
                    text=msg,
                    target=self.config.get('room_music')
                )
            )
            self.bot_was_last_message = True
        else:
            pass

    def run_later(self, coro):
        '''
        run a slow job in the background.
        opsdroid runs timed jobs one after another, so a job that sleeps
        would hold up the timed jobs of every skill
        '''
        task = create_task(coro)
        self.background_tasks.add(task)
        task.add_done_callback(self.finished_later)

    def finished_later(self, task):
        self.background_tasks.discard(task)
        if not task.cancelled() and task.exception():
            _LOGGER.error('Timed job failed', exc_info=task.exception())


    @match_always
    async def who_last_said(self, event):
        if hasattr(event, 'target') and event.target == self.config.get('room_music'):
            self.bot_was_last_message = False


    ##################################################################
    #
    #   Permissions
    #       The bot holds the radio's admin password, so it has to decide
    #       who may use it. With no allowed_users set, nobody can.
    #
    ##################################################################
    def is_allowed(self, message):
        # user_id is the account's full id. The display name in message.user can be set to anything
        # Entries can hold a wildcard: '*' is everyone, '*:example.org' everyone on that server
        allowed_users = self.config.get('allowed_users') or []
        if not any(fnmatchcase(message.user_id or '', pattern) for pattern in allowed_users):
            return False
        allowed_rooms = self.config.get('allowed_rooms')
        return not allowed_rooms or message.target in allowed_rooms

    async def refuse(self, message):
        await message.respond(Message(text='Sorry, you are not allowed to control the radio'))


    ##################################################################
    #
    #   2. MorphOvum
    #       MorphOvum interaction functionality
    #
    ##################################################################
    def fetch(self, path, data=None):
        '''blocking request to the api. posts if there is data'''
        url = self.config.get('morphovum_api_link') + path
        if data is None:
            response = self.session.get(url, timeout=10)
        else:
            response = self.session.post(url, data=data, timeout=10)
        return json.loads(response.text)

    def auth(self):
        '''log in. returns False when the radio is down or refuses the login'''
        try:
            self.session.post(
                self.config.get('morphovum_api_link') + 'admin',
                data={
                    'password_hash':sha256(self.config.get('morphovum_admin_cred').encode('utf-8')).hexdigest()
                },
                timeout=10
            )
            authed = self.fetch('admin')['data']
            if authed and not self.api_methods:
                self.api_methods = self.fetch('help')['data']
        except Exception as error:
            _LOGGER.error('Could not log in to the radio: %s', error)
            authed = False
        return authed

    async def load_api_methods(self):
        '''the radio may have been down when the bot started'''
        if not self.api_methods:
            await to_thread(self.auth)
        return self.api_methods or {}

    def append_webpage(self, text):
        return '🎵 ' + self.config.get('morphovum_webpage_link') + ' 🎵 ' + text + ' 🎵'

    async def api_request(self, api_call, arg=None, retry=True): 
        '''api request'''
        if api_call in await self.load_api_methods():
            path = api_call.replace('_', '/')
            if self.api_methods[api_call]['arg']:
                output = await to_thread(
                    self.fetch, path, {self.api_methods[api_call]['arg']:arg}
                )
            else:
                output = await to_thread(self.fetch, path)

            if output['err']:
                if output['msg'] == 'requires admin privileges':
                    # The login expired or the radio restarted. Log in again, but only once
                    if retry and await to_thread(self.auth):
                        return await self.api_request(api_call, arg, retry=False)
                output = 'Error: ' + output['msg']

            else:
                output = output['msg']
            return output

    
    @match_regex('^!mo reauth$')
    async def re_auth(self, message):
        if not self.is_allowed(message):
            await self.refuse(message)
            return
        await to_thread(self.auth)

    @match_crontab('0 0 1 * *', timezone="Europe/Zurich")
    #@match_crontab('* * * * *', timezone="Europe/Zurich")
    async def say_song_interval(self, event):
        self.run_later(self.say_song_later())

    async def say_song_later(self):
        await sleep(60 * randint(1, 60 * 24 * 30))
        song_data = await to_thread(self.fetch, 'music/currenttrack')

        if song_data['err']:
            msg = 'Error: ' + song_data['msg']
        else:
            msg =  self.append_webpage(song_data['msg'])

        await self.avoid_spam_send(msg)

    @match_regex('^!s$')
    async def say_song(self, message):
        song_data = await to_thread(self.fetch, 'music/currenttrack')
        if song_data['err']:
            msg = 'Error: ' + str(song_data['msg'])
        elif song_data['data']['is_playing']:
            msg = self.append_webpage(song_data['msg'])
        else:
            msg = 'Music player is paused'
        
        await message.respond(
            Message(
                text=msg
            )
        )

    @match_regex('^!skip$')
    async def skip_song(self, message):
        if not self.is_allowed(message):
            await self.refuse(message)
            return

        song_data = await to_thread(self.fetch, 'music/skip')
        if song_data['err']:
            msg = 'Error: ' + str(song_data['msg'])
        else:
            msg = self.append_webpage(song_data['msg'])
        
        await message.respond(
            Message(
                text=msg
            )
        )

    @match_regex(r'^!mo (?P<player>(a|ambience)|(m|music)|(c|clips)|(playlist))[ _]{1}(?P<command>[\w_]+) ?(?P<arg>.+)?$')
    async def called_api_request(self, message):
        api_call = ''

        player = message.entities['player']['value']
        if player in {'m', 'music'}:
            api_call += 'music_'
        elif player in {'a', 'ambience'}:
            api_call += 'ambience_'
        elif player in {'c', 'clips'}:
            api_call += 'clips_'
        elif player in 'playlist':
            api_call +='playlist_'

        api_call += message.entities['command']['value']

        if api_call not in PUBLIC_COMMANDS and not self.is_allowed(message):
            await self.refuse(message)
            return

        if api_call in await self.load_api_methods():
            if self.api_methods[api_call]['arg']:
                output = await self.api_request(api_call, arg=message.entities['arg']['value'])
            else:
                output = await self.api_request(api_call)
            
            if output:
                await message.respond(
                    Message(
                        text=self.append_webpage(output)
                    )
                )

    @match_regex('^!help morphovum')
    async def help_morphovum(self, event):
        '''
        Return help string to user
        '''
        text = 'Usage:<br>'
        text += '<b>!mo m ls .</b> | Look around base music directory<br>'
        text += '<b>!mo a toggle</b> | Toggle playing of ambience<br>'
        text += '<b>!mo m lsp rock/stoner</b> | Cue everything in rock/stoner dir<br>'
        text += '<b>!mo m lsa electronic</b> | Add and shuffle everything from electronic to current playlist<br>'
        text += '<b>!s</b> | Return the current song<br>'
        text += '<b>!mo c now</b> | Schedule a clip to be played now<br>'
        text += 'See https://github.com/dud1337/MorphOvum for more'

        await event.respond(
            Message(
                text=text
            )
        )

