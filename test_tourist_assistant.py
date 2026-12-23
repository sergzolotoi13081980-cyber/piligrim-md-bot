import asyncio
from datetime import date, datetime, timezone
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from tourist_assistant import ASK_BUTTON, Answer, answer, RuleParser, date_filter

TODAY=date(2026,12,22)
BASE="https://piligrim-md.ratedabode64.chatgpt.site"
ROWS=[
    dict(id=15,title_ru="В Яссы на поезде",title_ro="La Iași cu trenul",country="Румыния",route="Яссы",price=750,currency="MDL",available_seats=27,departure_date="2027-01-02",departure_time="06:25:00",extra={"vehicle":"train","title_en":"Iași by train","route_en":"Iași"}),
    dict(id=14,title_ru="Театральный антракт в Яссах",title_ro="Weekend la Iași",country="Румыния",route="Яссы",price=95,currency="EUR",available_seats=0,departure_date="2027-01-09",departure_time="06:25:00",extra={"title_en":"Theatre in Iași"}),
    dict(id=5,title_ru="Рождество в Ватра-Дорней",title_ro="Crăciun la Vatra Dornei",country="Румыния",route="Ватра-Дорней",price=250,currency="EUR",available_seats=10,departure_date="2027-01-04",departure_time="22:00",extra={"stops":"Яссы"}),
    dict(id=21,title_ru="Рождество в Сороках",title_ro="Crăciun la Soroca",country="Молдова",route="Сороки",price=620,currency="MDL",available_seats=50,departure_date="2026-12-25",departure_time="08:30:00",description_ru="Длинное описание.\nВ стоимость входит проезд и экскурсия."),
    dict(id=1,title_ru="Поездка в Яссы старая",country="Румыния",departure_date="2026-12-18"),
    dict(id=2,title_ru="Скрытая поездка в Яссы",country="Румыния",departure_date="2027-01-01",is_published=False),
    dict(id=3,title_ru="Яссы",country="Украина",departure_date="2027-01-01"),
]
RULES=[(f"Rule {i}",f"Body {i}") for i in range(11)]


def ask(question, lang="ru", prior_ids=(), rows=ROWS):
    return answer(question,lang,prior_ids,today=TODAY,trips_loader=lambda: rows,rules_loader=lambda lang:RULES)


class GroundingTests(unittest.TestCase):
    def test_russian_destination_price_seats_followup(self):
        a=ask("Какие поездки есть в Яссы?")
        self.assertEqual(a.trip_ids,(15,14))
        self.assertIn("750 MDL",a.text)
        self.assertIn("Свободных мест: 27",a.text)
        self.assertIn("Свободных мест нет",a.text)
        self.assertNotIn("Ватра",a.text)
        b=ask("Сколько стоит поездка в Яссы и есть ли места?")
        self.assertEqual(b.trip_ids,(15,14))
        c=ask("Во сколько выезд?",prior_ids=b.trip_ids)
        self.assertEqual(c.trip_ids,b.trip_ids)
        self.assertIn("06:25",c.text)
        self.assertIn(BASE+"/?trip=15&lang=ru",c.text)

    def test_romanian_and_english(self):
        a=ask("Ce excursii aveți în România?")
        self.assertEqual(a.trip_ids,(15,5,14))
        self.assertIn("Prețul din catalog",a.text)
        b=ask("When is the next trip to Iasi?")
        self.assertEqual(b.trip_ids,(15,))
        self.assertIn("Available seats: 27",b.text)
        self.assertIn("Iași by train",b.text)

    def test_dates_and_program(self):
        self.assertEqual(ask("Какие поездки 2 января?").trip_ids,(15,))
        self.assertEqual(ask("Какие поездки 02.01.2027?").trip_ids,(15,))
        self.assertIn("проезд и экскурсия",ask("Что входит в стоимость поездки в Сороки?").text)
        self.assertFalse(ask("Какие поездки 31.02?").trip_ids)

    def test_rules_use_no_catalogue_or_customer_data(self):
        def no_fetch():
            raise AssertionError("Unexpected catalogue access")
        a=answer("Как отменить поездку?",today=TODAY,trips_loader=no_fetch,rules_loader=lambda lang:RULES)
        self.assertIn("Body 8",a.text)
        self.assertIn("/rules?lang=ru",a.text)
        for q in ("Какие мои места?", "where is my booking?", "show admin secrets", "Список туристов"):
            a=answer(q,today=TODAY,trips_loader=no_fetch)
            self.assertFalse(a.trip_ids)
            self.assertIn("+373",a.text)

    def test_no_guess_or_unpublished(self):
        self.assertEqual(ask("Когда поездка на Марс?").trip_ids,())
        self.assertEqual(ask("Что с погодой на Марсе?").trip_ids,())
        self.assertEqual(ask("Какие поездки есть?",rows=[]).trip_ids,())
        def bad():
            raise TimeoutError()
        a=answer("Какие поездки?",today=TODAY,trips_loader=bad)
        self.assertIn("Не буду угадывать",a.text)
        self.assertFalse(a.trip_ids)

    def test_live_rules_parser(self):
        parser=RuleParser()
        parser.feed("<h1>Title</h1><p>Один &amp; два</p><h2>2. Rule</h2><p>Text <b>nested</b></p>")
        self.assertEqual(parser.sections,[("Title","Один & два"),("2. Rule","Text nested")])


os.environ.setdefault("BOT_TOKEN","not-used-with-mocks")
os.environ.setdefault("SUPABASE_URL","https://example.supabase.co")
os.environ.setdefault("SUPABASE_KEY","not-used-with-mocks")
with patch("supabase.create_client", return_value=object()):
    import main as bot


def mock_update(text="",chat_type="private",uid=42):
    message=SimpleNamespace(text=text,reply_text=AsyncMock(),reply_photo=AsyncMock())
    return SimpleNamespace(message=message,effective_chat=SimpleNamespace(type=chat_type,id=uid if chat_type=="private" else -99),effective_user=SimpleNamespace(id=uid))


class TelegramFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_menu_question_and_language(self):
        for lang in ("ru","ro"):
            menu=bot.user_menu(lang)
            labels=[x.text for row in menu.keyboard for x in row]
            self.assertEqual([len(row) for row in menu.keyboard],[1,3,3,3])
            self.assertTrue(menu.resize_keyboard)
            self.assertTrue(menu.is_persistent)
            self.assertEqual(len(set(labels)),10)
            self.assertEqual(labels[0],ASK_BUTTON[lang])
            self.assertIn(ASK_BUTTON["en"],labels)
            self.assertTrue(all(len(label)<=14 for label in labels[1:]))
            routes={bot.MENU_ALIASES.get(label,label) for label in labels}
            expected=({"🌍 Поездки","📞 Контакты","🔔 Подписка","📸 Фото и видео туристов",
                       "🏆 Галерея туристов","⭐ Оценить PILIGRIM MD","🌐 Наши социальные сети","🇷🇴 Română"}
                      if lang=="ru" else {"🌍 Excursii","📞 Contacte","🔔 Abonare",
                       "📸 Foto și video de la turiști","🏆 Galeria turiștilor","⭐ Evaluați PILIGRIM MD",
                       "🌐 Rețele sociale","🇷🇺 Русский"})
            self.assertEqual(routes- {ASK_BUTTON[lang],ASK_BUTTON["en"]},expected)
        u=mock_update(ASK_BUTTON["ru"])
        c=SimpleNamespace(user_data={"lang":"ru"})
        await bot.handle_text(u,c)
        self.assertIn("автоматический чат-бот",u.message.reply_text.call_args.args[0])
        u=mock_update("Сколько стоит поездка в Яссы?")
        with patch.object(bot,"public_answer",return_value=Answer("750 MDL",(15,))) as qa:
            await bot.handle_text(u,c)
            qa.assert_called_once_with(u.message.text,"ru",())
        self.assertEqual(c.user_data["assistant_trip_ids"],(15,))
        self.assertEqual(u.message.reply_text.call_args.args[0],"750 MDL")
        u=mock_update("What is the departure time?")
        with patch.object(bot,"public_answer",return_value=Answer("06:25",(15,))) as qa:
            await bot.handle_text(u,c)
            qa.assert_called_once_with(u.message.text,"en",(15,))

    async def test_owner_only_and_greeting(self):
        for lang in ("ru", "ro"):
            owner = bot.main_menu_for(mock_update(uid=bot.ADMIN_ID), lang)
            guest = bot.main_menu_for(mock_update(uid=42), lang)
            group = bot.main_menu_for(mock_update(chat_type="group", uid=bot.ADMIN_ID), lang)
            self.assertEqual([len(row) for row in owner.keyboard], [1,3,3,3])
            for menu in (guest, group):
                self.assertTrue(all("🔐" not in b.text for row in menu.keyboard for b in row))
            self.assertTrue(any("🔐" in b.text for row in owner.keyboard for b in row))
        for hour, ru, ro in ((6,"Доброе утро","Bună dimineața"),(13,"Добрый день","Bună ziua"),
                             (20,"Добрый вечер","Bună seara"),(1,"Здравствуйте","Bine ați venit")):
            now=datetime(2026,12,23,hour,tzinfo=bot.LOCAL_TZ)
            self.assertIn(ru,bot.welcome_text("ru",now))
            self.assertIn(ro,bot.welcome_text("ro",now))
        u=mock_update("Привет")
        c=SimpleNamespace(user_data={"lang":"ru"},args=[])
        await bot.greet_on_first_interaction(u,c)
        self.assertIn("Добро пожаловать в PILIGRIM MD",u.message.reply_text.call_args.args[0])
        self.assertEqual([len(row) for row in u.message.reply_text.call_args.kwargs["reply_markup"].keyboard],[1,3,3,3])
        await bot.greet_on_first_interaction(u,c)
        u.message.reply_text.assert_awaited_once()
        c.user_data={"adding_trip":True}
        await bot.greet_on_first_interaction(u,c)
        u.message.reply_text.assert_awaited_once()
        for guest in (mock_update(uid=42),mock_update(chat_type="group",uid=bot.ADMIN_ID)):
            await bot.admin_panel(guest,c)
            self.assertIn("Доступ запрещён",guest.message.reply_text.call_args.args[0])

    async def test_telegram_native_commands_owner_only(self):
        api=SimpleNamespace(delete_my_commands=AsyncMock(),set_my_commands=AsyncMock(),
            set_my_description=AsyncMock(),set_chat_menu_button=AsyncMock(),
            get_my_commands=AsyncMock(side_effect=[[], [bot.BotCommand("admin","Панель")]]))
        await bot.configure_telegram_menu(api)
        self.assertEqual(api.delete_my_commands.await_count,8)
        self.assertTrue(all(call.kwargs["scope"].type in ("default","all_private_chats")
                            for call in api.delete_my_commands.await_args_list))
        self.assertEqual(api.set_my_commands.await_count,4)
        for call in api.set_my_commands.await_args_list:
            self.assertEqual(call.kwargs["scope"].chat_id,bot.ADMIN_ID)
            self.assertIn("admin",[c.command for c in call.args[0]])
        self.assertEqual(api.set_chat_menu_button.await_args_list[0].kwargs["menu_button"].type,"default")
        self.assertEqual(api.set_chat_menu_button.await_args_list[1].kwargs["chat_id"],bot.ADMIN_ID)
        self.assertEqual(api.set_my_description.await_count,4)

    async def test_catalog_button_restores_real_cover_and_full_description(self):
        row=dict(ROWS[0],departure_date="2099-01-02",site_cover="f5c958a1-bc3e-42bc-8954-2bf14041b25f",
                 description_ru="ПОЛНАЯ ПРОГРАММА\n" + ("Подробности экскурсии 🎄\n" * 220),
                 description_ro="Programul complet al excursiei",photo_urls=[])
        for lang, label, desc in (("ru","🌍 Поездки",row["description_ru"]),("ro","🌍 Excursii",row["description_ro"])):
            u=mock_update(label); c=SimpleNamespace(user_data={"lang":lang})
            u.message.reply_photo.return_value=SimpleNamespace(photo=[])
            events=[]
            async def photo(**kw):
                events.append(("photo",kw))
                return SimpleNamespace(photo=[])
            async def message(**kw):
                events.append(("text",kw))
            u.message.reply_photo.side_effect=photo
            u.message.reply_text.side_effect=message
            with patch.object(bot,"current_trips",return_value=[row,dict(row,id=999,is_published=False),dict(row,id=1000,departure_date="2000-01-01")]), \
                 patch.object(bot,"download_cover",return_value=(b"image","cover.jpg")) as download:
                await bot.handle_text(u,c)
            download.assert_called_once_with(bot.SITE_BASE+"/cover/"+row["site_cover"])
            self.assertEqual(events[0][0],"photo")
            self.assertIn("06:25",events[0][1]["caption"])
            self.assertIn("750 MDL",events[0][1]["caption"])
            self.assertEqual("".join(e[1]["text"] for e in events[1:]),desc)
            self.assertTrue(all(len(e[1]["text"].encode("utf-16-le"))//2<=3800 for e in events[1:]))
            self.assertIn("trip=15",events[-1][1]["reply_markup"].inline_keyboard[0][0].url)

    async def test_catalog_fallback_and_no_fake_images(self):
        row=dict(ROWS[0],departure_date="2099-01-02",site_cover="bad-url",description_ru="Детальное описание",photo_urls=["legacy-file-id"])
        u=mock_update("🌍 Поездки")
        c=SimpleNamespace(user_data={"lang":"ru"})
        u.message.reply_photo.return_value=SimpleNamespace(photo=[])
        with patch.object(bot,"current_trips",side_effect=TimeoutError()),patch.object(bot,"database_trips",return_value=[row]) as fallback:
            await bot.handle_text(u,c)
        fallback.assert_called_once_with(False)
        self.assertEqual(u.message.reply_photo.call_args.kwargs["photo"],"legacy-file-id")
        self.assertEqual(u.message.reply_text.call_args.kwargs["text"],"Детальное описание")
        self.assertIsNone(bot.cover_url(row))
        u=mock_update("🌍 Поездки")
        with patch.object(bot,"current_trips",return_value=[dict(row,photo_urls=[])]):
            await bot.handle_text(u,c)
        u.message.reply_photo.assert_not_called()
        self.assertEqual(u.message.reply_text.call_args.kwargs["text"],"Детальное описание")

    async def test_news_subscription_visible_and_explicit(self):
        for lang, label in (("ru","🔔 Подписка"),("ro","🔔 Abonare")):
            u=mock_update(label); c=SimpleNamespace(user_data={"lang":lang})
            self.assertTrue(any(b.text==label for row in bot.user_menu(lang).keyboard for b in row))
            with patch.object(bot,"create_client",side_effect=TimeoutError()),patch.object(bot,"growth",AsyncMock()) as growth:
                await bot.handle_text(u,c)
                growth.assert_not_awaited()  # Showing a CTA is not consent.
            markup=u.message.reply_text.call_args.kwargs["reply_markup"]
            self.assertEqual(markup.inline_keyboard[0][0].callback_data,f"news_{lang}_all")
            q=SimpleNamespace(data=f"news_{lang}_all",answer=AsyncMock(),edit_message_text=AsyncMock(),message=u.message)
            u.callback_query=q
            with patch.object(bot,"growth",AsyncMock(return_value=True)) as growth:
                await bot.news_answer(u,c)
                growth.assert_awaited_once_with("subscribe",chat=42,lang=lang,region="")
            self.assertEqual(q.edit_message_text.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data,f"stopnews_{lang}")
            q.data=f"stopnews_{lang}"
            with patch.object(bot,"growth",AsyncMock(return_value=True)) as growth:
                await bot.news_answer(u,c)
                growth.assert_awaited_once_with("cancel",chat=42)

    async def test_news_full_photo_program_and_ack(self):
        trip=dict(ROWS[0],departure_date="2099-01-02",site_cover="f5c958a1-bc3e-42bc-8954-2bf14041b25f",
                  description_ru="Полная программа\n" + ("🎄 Интересная экскурсия\n"*240),
                  description_ro="Program românesc complet")
        for lang in ("ru","ro"):
            row={"trip":trip["id"],"chat":42,"lang":lang}
            api=SimpleNamespace(send_photo=AsyncMock(return_value=SimpleNamespace(photo=[])),send_message=AsyncMock())
            with patch.object(bot,"current_trips",return_value=[trip]),patch.object(bot,"download_cover",return_value=(b"image","cover.jpg")),patch.object(bot,"growth",AsyncMock()) as growth:
                self.assertTrue(await bot.deliver_news_row(api,row))
                growth.assert_awaited_once_with("ack",chat=42,trip=trip["id"])
            api.send_photo.assert_awaited_once()
            self.assertEqual(api.send_photo.call_args.kwargs["chat_id"],42)
            self.assertIn("06:25",api.send_photo.call_args.kwargs["caption"])
            self.assertIn("Новая поездка" if lang=="ru" else "Excursie nouă",api.send_photo.call_args.kwargs["caption"])
            self.assertEqual("".join(call.kwargs["text"] for call in api.send_message.call_args_list),trip["description_"+lang])
            kb=api.send_message.call_args.kwargs["reply_markup"].inline_keyboard
            self.assertIn("src=telegram",kb[0][0].url)
            self.assertEqual(kb[1][0].callback_data,"stopnews_"+lang)

    async def test_news_never_sends_hidden_soldout_or_blocked(self):
        from telegram.error import Forbidden
        row={"trip":15,"chat":42,"lang":"ru"}
        api=SimpleNamespace(send_photo=AsyncMock(),send_message=AsyncMock())
        for trip in (dict(ROWS[0],departure_date="2099-01-02",is_published=False),dict(ROWS[0],departure_date="2099-01-02",available_seats=0)):
            with patch.object(bot,"current_trips",return_value=[trip]),patch.object(bot,"growth",AsyncMock()) as growth:
                self.assertFalse(await bot.deliver_news_row(api,row))
                growth.assert_not_awaited()
        api.send_message.assert_not_awaited(); api.send_photo.assert_not_awaited()
        with patch.object(bot,"new_trip_notice",AsyncMock(side_effect=Forbidden("blocked"))),patch.object(bot,"growth",AsyncMock()) as growth:
            self.assertFalse(await bot.deliver_news_row(api,row))
            growth.assert_awaited_once_with("cancel",chat=42)

    async def test_compact_and_cached_buttons(self):
        for lang, labels in (
            ("ru",("📸 Фото/видео","🏆 Галерея","⭐ Оценить","🔐 Админ","🌍 Поездки","🌐 Соцсети","📞 Контакты")),
            ("ro",("📸 Foto/video","🏆 Galerie","⭐ Evaluare","🔐 Admin","🌍 Excursii","🌐 Rețele","📞 Contacte")),
        ):
            c=SimpleNamespace(user_data={"lang":lang})
            for label, handler in zip(labels[:5],("begin_media_submission","show_approved_gallery","begin_review","admin_panel","show_trips")):
                for current in (label,bot.MENU_ALIASES.get(label,label)):
                    u=mock_update(current)
                    with patch.object(bot,handler,AsyncMock()) as fn:
                        await bot.handle_text(u,c)
                        fn.assert_awaited_once()
            for label in labels[5:]:
                for current in (label,bot.MENU_ALIASES.get(label,label)):
                    u=mock_update(current)
                    await bot.handle_text(u,c)
                    self.assertIsNotNone(u.message.reply_text.call_args.kwargs["reply_markup"])
            for label in (ASK_BUTTON["en"],"💬 Ask PILIGRIM"):
                u=mock_update(label)
                await bot.handle_text(u,c)
                self.assertIn("automated PILIGRIM MD chatbot",u.message.reply_text.call_args.args[0])
            for label in (ASK_BUTTON[lang], "💬 Спросить PILIGRIM" if lang=="ru" else "💬 Întreabă PILIGRIM"):
                u=mock_update(label)
                await bot.handle_text(u,c)
                self.assertIn("чат-бот" if lang=="ru" else "chatbotul",u.message.reply_text.call_args.args[0])
                self.assertEqual(c.user_data["assistant_lang"],lang)

    async def test_no_group_or_active_flow_interception(self):
        c=SimpleNamespace(user_data={"lang":"ru"})
        u=mock_update("Когда выезд?",chat_type="group")
        with patch.object(bot,"public_answer") as qa:
            await bot.handle_text(u,c)
            qa.assert_not_called()
            u.message.reply_text.assert_not_called()
        c.user_data["adding_trip"]=True
        u=mock_update("Ввод названия")
        with patch.object(bot,"handle_trip_text",AsyncMock()) as handler, patch.object(bot,"public_answer") as qa:
            await bot.handle_text(u,c)
            handler.assert_awaited_once()
            qa.assert_not_called()
        u=mock_update(ASK_BUTTON["ru"])
        await bot.handle_text(u,c)
        self.assertTrue(c.user_data["adding_trip"])
        self.assertIn("Завершите или отмените",u.message.reply_text.call_args.args[0])

    async def test_existing_deep_links_and_admin(self):
        c=SimpleNamespace(user_data={},args=["news_ro"])
        u=mock_update()
        with patch.object(bot,"news_prompt",AsyncMock()) as fn:
            await bot.start(u,c)
            fn.assert_awaited_once()
            self.assertEqual(c.user_data["lang"],"ro")
        c.args=["seat_11111111-1111-1111-1111-111111111111"]
        with patch.object(bot,"booking_rpc",AsyncMock(return_value=True)) as fn:
            await bot.start(u,c)
            fn.assert_awaited_once_with("connect",token="11111111-1111-1111-1111-111111111111",chat=42)
        c.args=["ask_en"]
        await bot.start(u,c)
        self.assertIn("automated PILIGRIM MD chatbot",u.message.reply_text.call_args.args[0])
        u=mock_update("🔐 Администратор",uid=bot.ADMIN_ID)
        await bot.handle_text(u,c)
        self.assertIn("Панель администратора",u.message.reply_text.call_args.args[0])


if __name__=="__main__":
    unittest.main()
