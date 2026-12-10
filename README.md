# HFpager-bot

This is Telegram-bot for HFpagerNG  
  
Register bot on BotFather
Install ```termux``` app from F-Droid or Google Play  
Create ```config.ini``` from ```config.ini.sample``` and edit:
```
[telegram]
token = ТОКЕН
chat_id = ИД_ЧАТА
;beacon_chat_id = ИД_ЧАТА_МАЯКОВ

[system]
log_level = INFO ;DEBUG/INFO...
os_type = LINUX ;ANDROID/LINUX
hfpager_path = /usr/local/hfpager/ ;можно '$HOME/' или '~/...'
;weather_prefix = x ;префикс запроса погоды: x или w
;run_pager = false
;hfpgate = false
;owm_api_key = АПИ_КЕЙ_ОВМ

[hfpager]
callsign = ПОЗЫВНОЙ_ШЛЮЗА
msg_end = de ПОЗЫВНОЙ
my_id = ИД_МОЕГО_ПЕЙДЖЕРА
;abonent_id = ИД_ПЕЙДЖЕРА_КОРРЕСПОНДЕНТА_ПО_УМОЛЧАНИЮ
;geo_delta = СМЕЩЕНИЕ_КООРДИНАТ
```


After install python and modules and run Bot
On Android:
```bash
cd ~/
pkg upgrade
pkg install python
pkg install git
termux-setup-storage
termux-wake-lock
```
On Android or Linux:
```
git clone https://github.com/R6DJO/HFpager-bot.git
cd HFpager-bot
pip install -r requirements.txt
nohup python bot4.py -c config.ini &
tail -f bot.log
```

## Using the bot in Telegram

```>blah blah blah``` - sends _blah blah blah_ to the default ID  
```>123 blah blah blah``` - sends _blah blah blah_ to ID: 123  
```>123! blah blah``` - sends to ID: 123 with repeat until ACK (! option)  
```>123 s=6 blah``` - optional air speed: s=n (e.g. s=6, s=2.5)  
Bot commands: ```/help```, ```/start``` - help; ```/bat```, ```/battery``` - battery status (Android/Termux only)  

## Using on air (HFpager)

Received by HFpagerNG messages are forwarded to the chat. The bot also understands commands in incoming messages:

```55.75,37.62``` - coordinates anywhere in the text - the bot replies with a nakarte.me map link  
```=x55.75,37.62``` - weather forecast for the coordinates (prefix is set by weather_prefix: x or w)  
```=g``` or ```=t``` - resend the last message from the mailbox to your ID  
```/ping``` - the bot sends ACK with ERR%  

To use with HFpager Demo, change ```ru.radial.nogg.hfpager``` to ```ru.radial.demo.hfpager``` in the ```am start``` commands in bot4.py
