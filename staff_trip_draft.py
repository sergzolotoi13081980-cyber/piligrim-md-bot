"""Operator draft form only. No provider, DB, or owner privileges here."""
import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
LOCAL=ZoneInfo("Europe/Chisinau")
FIELDS=(
 ("title_ru","Введите название поездки на русском:"),
 ("title_ro","Введите название поездки на румынском:"),
 ("description_ru","Введите описание поездки на русском (до 4000 символов):"),
 ("description_ro","Введите описание поездки на румынском (до 4000 символов):"),
 ("country","Введите страну:"),
 ("route","Введите маршрут:"),
 ("departure_date","Введите дату выезда ГГГГ-ММ-ДД:"),
 ("departure_time","Введите время выезда ЧЧ:ММ (Кишинёв):"),
 ("currency","Выберите валюту: MDL / EUR / RON / USD:"),
 ("price","Введите полную цену поездки, не аванс:"),
 ("available_seats","Количество мест (0–999), «-» для 50 мест:"),
 ("vehicle","Выберите транспорт: Автобус / Микроавтобус / Поезд / Самолёт / Уточняется:"),
)
VEHICLES={"автобус":"bus","микроавтобус":"mini","поезд":"train","самолёт":"plane","самолет":"plane","уточняется":"","bus":"bus","mini":"mini","train":"train","plane":"plane"}
VEHICLE_LABEL={"bus":"Автобус","mini":"Микроавтобус","train":"Поезд","plane":"Самолёт","":"Уточняется"}
CURRENCIES={"MDL","EUR","RON","USD"}
def parse_field(key,raw,data,now=None):
    if not isinstance(raw,str): raise ValueError("Неверный формат.")
    text=raw.strip()
    if key in ("title_ru","title_ro","description_ru","description_ro","country","route"):
        cap=4000 if key.startswith("description") else 500 if key=="route" else 120 if key=="country" else 180
        if not 1<=len(text)<=cap or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]",text):
            raise ValueError("Введите текст допустимой длины.")
        return text
    if key=="departure_date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",text):raise ValueError("Дата ГГГГ-ММ-ДД.")
        d=datetime.strptime(text,"%Y-%m-%d").date()
        if d<(now or datetime.now(LOCAL)).date():raise ValueError("Дата должна быть будущей.")
        return d.isoformat()
    if key=="departure_time":
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d",text):raise ValueError("Время ЧЧ:ММ.")
        at=datetime.strptime(data["departure_date"]+" "+text,"%Y-%m-%d %H:%M").replace(tzinfo=LOCAL)
        if at<=(now or datetime.now(LOCAL)):raise ValueError("Время отправления должно быть будущим.")
        return text
    if key=="currency":
        c=text.upper().split()[-1] if text else ""
        if c not in CURRENCIES:raise ValueError("Только MDL, EUR, RON или USD.")
        return c
    if key=="price":
        s=text.replace(",",".")
        if not re.fullmatch(r"\d{1,8}(\.\d{1,2})?",s):raise ValueError("Допустима сумма до 2 знаков после запятой.")
        return format(Decimal(s),".2f")
    if key=="available_seats":
        if text=="-":return 50
        if not re.fullmatch(r"\d{1,3}",text):raise ValueError("Количество мест от 0 до 999.")
        return int(text)
    if key=="vehicle":
        if text.lower() not in VEHICLES:raise ValueError("Выберите предложенный транспорт.")
        return VEHICLES[text.lower()]
    raise ValueError("Неизвестное поле.")
def validate_trip(data,now=None):
    if set(data)!=set(k for k,_ in FIELDS):raise ValueError("Не все поля заполнены.")
    values={}
    for key,_ in FIELDS:
        raw=data[key]
        if key=="available_seats":
            if type(raw) is not int:raise ValueError("Неверное число мест.")
            raw=str(raw)
        elif key=="vehicle" and raw=="":raw="Уточняется"
        values[key]=parse_field(key,raw,values,now)
    return values
def summary(data):
    return ("Проверьте черновик PILIGRIM MD:\n"+data["title_ru"]+" / "+data["title_ro"]+"\n"+
            data["country"]+" · "+data["route"]+"\n"+data["departure_date"]+" · "+data["departure_time"]+
            "\n"+VEHICLE_LABEL[data["vehicle"]]+" · Мест: "+str(data["available_seats"])+
            "\nЦена: "+data["price"]+" "+data["currency"]+
            "\n\nБудет сохранён только скрытый черновик. Владелец утверждает аванс до публикации. Фото можно добавить в рабочем кабинете сайта.")
