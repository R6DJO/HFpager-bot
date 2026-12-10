#!/usr/bin/env python
"""Telegram bot for HFpager"""
import argparse
import configparser
import json
import logging
import os
from pprint import pformat
import random
import re
import subprocess
from sys import exit as sysexit
from time import sleep, time
from datetime import datetime
from textwrap import shorten
from threading import Thread

import telebot
from telebot.util import smart_split

from utils import get_weather, get_speed

parser = argparse.ArgumentParser(
    description="Telegram bot for HFpager/gate (see dxsoft.com)."
)
parser.add_argument(
    "-c", "--conf", dest="configfile", type=str, required=True, default=None
)
args = parser.parse_args()

try:
    config = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
    config.read(args.configfile)

    MY_ID = config.getint("hfpager", "my_id")
    ABONENT_ID = config.getint("hfpager", "abonent_id", fallback=999)
    CALLSIGN = config.get("hfpager", "callsign")
    MSG_END = config.get("hfpager", "msg_end", fallback="")
    MSG_END = " " + MSG_END if MSG_END != "" else ""
    GEO_DELTA = config.getfloat("hfpager", "geo_delta", fallback=0.0)

    TOKEN = config.get("telegram", "token")
    CHAT_ID = config.getint("telegram", "chat_id")
    BEACON_CHAT_ID = config.getint("telegram", "beacon_chat_id", fallback=CHAT_ID)
    OWNER_CHAT_ID = config.getint("telegram", "owner_chat_id", fallback=CHAT_ID)

    OS_TYPE = config.get("system", "os_type")
    RUN_PAGER = config.getboolean("system", "run_pager", fallback=False)
    HFPGATE = config.getboolean("system", "hfpgate", fallback=False)
    HFPAGER_PATH = config.get("system", "hfpager_path")
    # Issue #17: config may write the folder relative to the home directory,
    # as '$HOME/...' or '~/...' - the tilde and $HOME are expanded once here so
    # every use below (os.walk, cd in start.sh, to_send paths) sees a real path.
    HFPAGER_PATH = os.path.expandvars(os.path.expanduser(HFPAGER_PATH))
    LOG_LEVEL = config.get("system", "log_level", fallback="WARNING")
    OWM_API_KEY = config.get("system", "owm_api_key", fallback="NO_OWM_API_TOKEN")
    WEATHER_PREFIX = config.get("system", "weather_prefix", fallback="x").lower()
    if WEATHER_PREFIX not in ("x", "w"):
        print("ERROR: weather_prefix must be 'x' or 'w' in configfile.")
        sysexit(1)
except configparser.Error as e:
    print(f"ERROR: {e} in configfile {args.configfile} or file not exist.")
    sysexit(1)

logging.basicConfig(
    filename="bot.log",
    level=LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(message)s",
)


message_dict = {}
sent_msg_ids = {}
mailbox = {}


def bot_polling():
    """Poll Telegram for incoming messages until the bot stops."""
    logging.info("Bot polling is running")
    while True:
        try:
            logging.debug("Bot polling")
            bot.polling(interval=5)
        except Exception as ex:
            logging.error("Bot polling error: %s", ex)
            logging.debug("Error: %s", ex, exc_info=True)


def hfpager_restart():
    """Keep HFpager.app alive on Android by waking it with an empty intent."""
    logging.info("HFpager restart thread started")
    start_hfpager()
    while True:
        try:
            subprocess.run(
                "am start --user 0 "
                "-n ru.radial.nogg.hfpager/"
                "ru.radial.full.hfpager.MainActivity "
                '-a "android.intent.action.SEND" '
                '--es "android.intent.extra.TEXT" "notext" '
                '-t "text/plain" '
                '--ei "android.intent.extra.INDEX" "99999"',
                stdout=subprocess.PIPE,
                shell=True,
                check=False,
                timeout=10,
            )
        except subprocess.SubprocessError as ex:
            logging.error("HFpager restart thread: %s", ex)
            logging.debug("Error: %s", ex, exc_info=True)
        finally:
            sleep(300)


def hfpager_bot():
    """Watch the pager message directory and forward new files to parse_file().

    Runs forever, polling the directory every 2 seconds.
    """
    if OS_TYPE == "ANDROID":
        pager_dir = (
            "/data/data/com.termux/files/home/storage/shared/" "Documents/HFpager/"
        )
    elif OS_TYPE == "LINUX":
        pager_dir = HFPAGER_PATH + "data/MESSAGES.DIR/"
    else:
        pager_dir = "./"

    while True:
        try:
            logging.info("HFpager message parsing is running")

            # Initialize list of starting files
            start_file_list = []
            for root, _, files in os.walk(pager_dir):
                for file in files:
                    start_file_list.append(os.path.join(root, file))

            while True:
                # Initialize list of current files
                current_file_list = []
                for root, _, files in os.walk(pager_dir):
                    for file in files:
                        current_file_list.append(os.path.join(root, file))

                # Calculate the difference between current and starting files
                delta = list(set(current_file_list) - set(start_file_list))
                logging.debug("New files: %s", delta)

                # Parse new files
                for file in delta:
                    mesg = open(file, "r", encoding="cp1251")
                    text = mesg.read()
                    parse_file(file.replace(pager_dir, ""), text)

                # Update starting files
                start_file_list = current_file_list.copy()
                sleep(2)
        except Exception as ex:
            logging.error("HFpager file parsing error: %s", ex)
            logging.debug("Error: %s", ex, exc_info=True)
        finally:
            sleep(2)


def start_hfpager():
    """Start the HFpager app (Android intent, or start.sh on Linux)."""
    if OS_TYPE == "ANDROID":
        subprocess.run(
            "am start --user 0 "
            "-n ru.radial.nogg.hfpager/"
            "ru.radial.full.hfpager.MainActivity ",
            stdout=subprocess.PIPE,
            shell=True,
            check=False,
            timeout=10,
        )
        logging.info("HFpager started")
    elif OS_TYPE == "LINUX" and RUN_PAGER is True:
        subprocess.run(
            f"cd {HFPAGER_PATH}/bin/; ./start.sh; exit",
            shell=True,
            check=False,
            timeout=10,
        )
        logging.info("HFpager started")


def send_edit_msg(key, message):
    """Send a message to the chat, or edit an existing one.

    If the same text is already known (received from the radio or sent
    before), edit that Telegram message instead of sending a duplicate.
    Message ids are tracked in sent_msg_ids and message_dict.
    """
    text = message.split("\n", maxsplit=1)[-1].strip()

    if text in sent_msg_ids:
        result = bot.edit_message_text(
            chat_id=CHAT_ID,
            text=message,
            message_id=sent_msg_ids[text]["message_id"],
        )
        message_dict[key] = {"message_id": sent_msg_ids[text]["message_id"]}
        del sent_msg_ids[text]

    elif key in message_dict:
        bot.edit_message_text(
            chat_id=CHAT_ID, text=message, message_id=message_dict[key]["message_id"]
        )

    else:
        result = bot.send_message(chat_id=CHAT_ID, text=message)
        message_dict[key] = {"message_id": result.message_id}


def parse_file(dir_filename, text):
    """Parse an HFpager message file.

    Extracts metadata (date, message type, ids) from the file name and
    forwards the message to the Telegram chat according to its type
    (received, acknowledged, intercepted, sent, beacon).
    """
    dirname, filename = dir_filename.split("/")
    logging.debug(dir_filename)

    # HFpager file name structure
    pattern = (
        r"(?P<DT_DATE>[\d-]{10})\.(?P<MSG_TYPE>[\D]{3})/"
        r"(?P<DT_TIME>[\d]{6})-(?P<F1>[\D])(?P<F2>[\D])-"
        r"(?P<F3>[\d]{0,1})(?P<F4>[\d])-(?P<MSG_NUM>[\d]{3})-"
        r"(?P<MSG_LEN>[0-9A-F]{2})-"
        r"(?P<HEAD_CRC>[0-9A-F]{4})-(?P<MSG_CRC>[0-9A-F]{4})-"
        r"(?P<ID_FROM>[\d]{1,5}|~)_(?P<ID_TO>[\d]{1,5}|~)\.TXT"
    )

    match_object = re.search(pattern, dir_filename)
    if match_object:
        msg_meta = match_object.groupdict()
        logging.debug(pformat(msg_meta))

    cur_date = dirname.split(".")[0]
    cur_time = filename.split("-")[0]
    key = f"{cur_date} {cur_time}"
    short_text = shorten(text, width=35, placeholder="...")

    if re.match(r"\d{6}-RO-0.+_" + str(MY_ID) + ".TXT", filename):
        logging.info("HFpager private message received: %s", text)
        bot.send_message(chat_id=CHAT_ID, text=text)
        detect_request(text)
    elif re.match(r"\d{6}-RO-[2,3].+_" + str(MY_ID) + ".TXT", filename):
        logging.info(
            "HFpager private message received and acknowledgment " "sent: %s",
            short_text,
        )
        bot.send_message(chat_id=CHAT_ID, text=f"√ {text}")
        detect_request(text)
    elif re.match(r"\d{6}-RE.+~_~.TXT", filename):
        logging.info("HFpager message intercepted: %s", text)
        bot.send_message(chat_id=BEACON_CHAT_ID, text=text, disable_notification=True)
        detect_request(text)
    elif re.match(r"\d{6}-R", filename):
        logging.info("HFpager message intercepted: %s", text)
        bot.send_message(chat_id=CHAT_ID, text=text, disable_notification=True)
        detect_request(text)
    elif re.match(r"\d{6}-S[1-9]-\dP", filename):
        logging.info(
            "HFpager message sent and acknowledgment " "received: %s", short_text
        )
        send_edit_msg(key, f"√ {text}")
    elif re.match(r"\d{6}-S[1-9]-\dN", filename):
        logging.info(
            "HFpager message sent and not " "acknowledgment received: %s", short_text
        )
        send_edit_msg(key, f"X {text}")
    elif re.match(r"\d{6}-S[1-9]-\d0", filename):
        logging.info("HFpager message sent: %s", short_text)
        send_edit_msg(key, f"{text}")
    elif re.match(r"\d{6}-B", filename):
        logging.info("HFpager beacon intercepted: %s", text)
        bot.send_message(chat_id=BEACON_CHAT_ID, text=text, disable_notification=True)


def detect_request(msg_full):
    """Detect request commands embedded in a radio message."""
    msg_meta = {}
    msg_meta["FROM"], msg_meta["TO"] = 0, 0
    msg_head, msg_text = msg_full.split("\n", maxsplit=1)
    msg_head = msg_head.replace(" ", "")
    msg_text = msg_text.strip()
    # Parse message header metadata
    match = re.match(
        r"(?P<FROM>\d{1,5})(?P<CALLSIGN_FROM>.*)\(\d{3}\)>"
        r"(?P<TO>[0-9]{1,5})(?P<CALLSIGN_TO>.*),"
        r"(?P<SPEED>\d{1,2}\.{0,1}\d{0,1})Bd,ER="
        r"(?P<ERR>\d{1,2}\.{0,1}\d{0,1})",
        msg_head,
    )
    if match:
        msg_meta = match.groupdict()
        logging.debug(pformat(msg_meta))
        msg_meta["SPEED"] = get_speed(msg_meta["SPEED"])

    # Parse '{lat},{lon}' anywhere in the text -> map link
    match = re.search(
        r"(?P<LAT>-{0,1}\d{1,2}\.\d{1,8})," r"(?P<LON>-{0,1}\d{1,3}\.\d{1,8})", msg_text
    )
    if match:
        msg_geo = match.groupdict()
        msg_geo["LAT"] = round(float(msg_geo["LAT"]) + GEO_DELTA, 4)
        msg_geo["LON"] = round(float(msg_geo["LON"]) + GEO_DELTA, 4)
        dt_string = datetime.now().strftime("%d-%b-%Y%%20%H:%M")
        message = (
            f'https://nakarte.me/#m=13/{msg_geo["LAT"]}/{msg_geo["LON"]}'
            f'&l=Otm/Wp&nktp={msg_geo["LAT"]}/{msg_geo["LON"]}/{dt_string}'
        )
        logging.info("HFpager -> MapLink: %s", message)
        bot.send_message(chat_id=CHAT_ID, text=message)

    # Parse '=<x|w>{lat},{lon}' at the start -> weather request
    # (prefix is set by weather_prefix in config.ini)
    if not HFPGATE:
        match = re.match(
            rf"=[{WEATHER_PREFIX}{WEATHER_PREFIX.upper()}]"
            r"(?P<LAT>-{0,1}\d{1,2}\.\d{1,8}),"
            r"(?P<LON>-{0,1}\d{1,3}\.\d{1,8})",
            msg_text,
        )
        if match:
            msg_geo = match.groupdict()
            msg_geo["LAT"] = round(float(msg_geo["LAT"]) + GEO_DELTA, 4)
            msg_geo["LON"] = round(float(msg_geo["LON"]) + GEO_DELTA, 4)
            if int(msg_meta["TO"]) == MY_ID:
                logging.info(
                    "HFpager -> Weather: %s %s", msg_geo["LAT"], msg_geo["LON"]
                )
                bot.send_message(
                    chat_id=CHAT_ID,
                    text=(
                        f'{MY_ID}>{msg_meta["FROM"]} '
                        f'weather in {msg_geo["LAT"]},'
                        f'{msg_geo["LON"]}'
                    ),
                )
                if OWM_API_KEY != "NO_OWM_API_TOKEN":
                    weather = (
                        get_weather(OWM_API_KEY, msg_geo["LAT"], msg_geo["LON"])
                        + MSG_END
                    )
                else:
                    weather = "Sorry, no weather :("
                split = smart_split(weather, 250)
                for part in split:
                    pager_transmit(part, msg_meta["FROM"], msg_meta["SPEED"], 0)

    # Parse '=g' or '=t' at the start -> resend last message from the mailbox
    if not HFPGATE:
        match = re.match(r"=[gGtT]", msg_text)
        if match and msg_meta["TO"] == str(MY_ID):
            if msg_meta["FROM"] in mailbox:
                logging.info("%s request from mailbox", msg_meta["FROM"])
                pager_transmit(
                    mailbox[msg_meta["FROM"]] + MSG_END,
                    msg_meta["FROM"],
                    msg_meta["SPEED"],
                    0,
                )
            else:
                logging.info("No msg to %s in mailbox", msg_meta["FROM"])
                pager_transmit("No msg", msg_meta["FROM"], msg_meta["SPEED"], 0)

    # Parse '/ping' at the start -> send ACK
    match = re.match(r"/ping", msg_text)
    if match:
        text = msg_full.split(":", maxsplit=1)[0].strip()
        sleep(random.randrange(2, 30))
        pager_transmit(
            f'ACK ERR={msg_meta["ERR"]}%{MSG_END}',
            msg_meta["FROM"],
            msg_meta["SPEED"],
            0,
        )


def pager_transmit(message, abonent_id, speed, resend):
    """Transmit a pager message via HFpager.

    Android: sends an intent to the HFpager app.
    Linux: writes a message file to HFPAGER_PATH/data/to_send/ and renames
    it from new.ms to new.msg so that HFpager picks it up.
    """
    short_text = shorten(message, width=35, placeholder="...")
    logging.info(
        "HFpager send to ID:%s repeat:%s " "message: %s", abonent_id, resend, short_text
    )
    if OS_TYPE == "ANDROID":
        subprocess.run(
            "am start --user 0 "
            "-n ru.radial.nogg.hfpager/ru.radial.full.hfpager.MainActivity "
            '-a "android.intent.action.SEND" '
            f'--es "android.intent.extra.TEXT" "{message.strip()}" '
            '-t "text/plain" '
            f'--ei "android.intent.extra.INDEX" "{abonent_id}" '
            f'--es "android.intent.extra.SUBJECT" "Flags:1,{resend}"',
            stdout=subprocess.PIPE,
            shell=True,
            check=False,
            timeout=10,
        )
    elif OS_TYPE == "LINUX":
        ackreq = 1
        msg_shablon = (
            f"to={abonent_id},speed={speed},"
            f"askreq={ackreq},resend={resend}\n"
            f"{message.strip()}"
        )
        logging.debug(msg_shablon)
        with open(HFPAGER_PATH + "data/to_send/new.ms", "w", encoding="cp1251") as f:
            f.write(msg_shablon)
        os.rename(
            HFPAGER_PATH + "data/to_send/new.ms", HFPAGER_PATH + "data/to_send/new.msg"
        )
        sleep(1)


bot = telebot.TeleBot(TOKEN)


@bot.message_handler(commands=["help", "start"])
def send_welcome(message):
    """Send the welcome/help message."""
    bot.reply_to(
        message,
        f"""Привет, я HFpager Bot.
Я отправляю сообщения с шлюза {CALLSIGN}, мой ID:{MY_ID}\n
\nКак меня использовать:\n
`>blah blah blah` - отправит _blah blah blah_ на ID:{ABONENT_ID}\n
`>123 blah blah blah` - отправит _blah blah blah_ на ID:123\n
`>123! blah blah` - отправка на ID:123 с повтором до подтверждения\n
`>123 s=6 blah` - s=n - скорость передачи (например s=6 или s=2.5)\n
\nКоманды бота: /bat - статус батареи\n
\nВходящие по эфиру: координаты 55.75,37.62 в тексте - ссылка на карту;
=x55.75,37.62 - прогноз погоды; =g или =t - повторить последнее сообщение; /ping - ACK
""",
        parse_mode="markdown",
    )


@bot.message_handler(commands=["bat", "battery"])
def send_bat_status(message):
    """Send battery status (Termux on Android)."""
    try:
        battery = json.loads(
            subprocess.run(
                ["termux-battery-status"],
                stdout=subprocess.PIPE,
                check=False,
                timeout=10,
            ).stdout.decode("utf-8")
        )
        b_level = battery["percentage"]
        b_status = battery["status"]
        b_current = battery["current"] / 1000
        b_temp = battery["temperature"]
        bot.reply_to(
            message,
            f"""
Уровень заряда батареи: {b_level}%
Статус батареи: {b_status}
Температура: {b_temp:.0f}°C
Ток потребления: {b_current:.0f}mA
""",
        )
        logging.info("Запрошен статус питания")
    except subprocess.SubprocessError as ex:
        logging.error("HFpager battery-status error: %s", ex)
        bot.reply_to(message, "Статус питания недоступен :-(")


@bot.message_handler(func=lambda message: True)
def input_message(message):
    """Route incoming chat messages to the radio."""
    if message.date > start_time and message.chat.id == CHAT_ID:
        parse_bot_to_radio(message)


def parse_bot_to_radio(message):
    """Parse a chat message '[FROM>]TO[!] [SPEED=n] TEXT' and send it via HFpager."""
    reg = re.compile(
        "^(?P<FROM>[0-9]{0,5})>(?P<TO>[0-9]{0,5})"
        "(?P<REPEAT>!{0,1})"
        "\\s*(?P<SPEED>([sS]=[0-9]{1,2}\\.{0,1}[0-9]{0,1}){0,1})"
        "(?P<TEXT>[\\s\\S]+)"
    )

    match = re.match(reg, message.text)
    if match:
        msg_meta = match.groupdict()
        logging.info(pformat(msg_meta))

        # Empty or own FROM -> default recipient; add MSG_END suffix to TEXT
        if msg_meta["FROM"] == "" or msg_meta["FROM"] == str(MY_ID):
            msg_meta["TO"] = msg_meta["TO"] or str(ABONENT_ID)
            msg_meta["TEXT"] = msg_meta["TEXT"].strip() + MSG_END
            msg_meta["REPEAT"] = 1 if msg_meta["REPEAT"] else 0
            msg_meta["SPEED"] = get_speed(msg_meta["SPEED"].strip("sS="))

            short_text = shorten(message.text, width=35, placeholder="...")
            logging.info("Bot receive message: %s", short_text)

            pager_transmit(
                msg_meta["TEXT"], msg_meta["TO"], msg_meta["SPEED"], msg_meta["REPEAT"]
            )

            message = bot.send_message(chat_id=CHAT_ID, text=short_text)

            sent_msg_ids[msg_meta["TEXT"]] = {"message_id": message.message_id}
            mailbox[msg_meta["TO"]] = msg_meta["TEXT"]


start_time = int(time())

if __name__ == "__main__":
    print("Bot starting...")
    to_radio = Thread(target=bot_polling)
    to_web = Thread(target=hfpager_bot)
    antisleep = None
    if OS_TYPE == "ANDROID":
        antisleep = Thread(target=hfpager_restart)
    to_radio.start()
    to_web.start()
    if antisleep:
        antisleep.start()
    to_radio.join()
    to_web.join()
    if antisleep:
        antisleep.join()
