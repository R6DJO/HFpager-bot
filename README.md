# HFpager-bot

This is Telegram-bot for HFpagerNG  
  
Register bot on BotFather
Install ```termux``` app from F-Droid or Google Play  
Download ```bot4```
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

Send a message ```blah blah blah``` to the chat and the bot will pass it with HFpager to ID: ИД_ПО_УМОЛЧАНИЮ  
Send ```>123 blah blah blah``` and the bot will pass it with HFpager to ID: 123  
Send ```! blah blah blah``` and the HFpager repeat send until ACK
Received by HFpagerNG messages are forwarded to the chat.

To use with HFpager Demo, change ```ru.radial.nogg.hfpager``` to ```ru.radial.demo.hfpager``` in the ```am start``` commands in bot4.py
