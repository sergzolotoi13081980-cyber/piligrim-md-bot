import unittest,os
from unittest.mock import patch
from tourist_assistant import answer,BASE
def no_fetch():raise AssertionError("This navigation answer must not fetch catalogue or rules")
class PublicFAQ(unittest.TestCase):
    def test_install_ru_ro_en(self):
        for question,lang in [('Как установить приложение?','ru'),('Unde pot instala aplicația?','ro'),('How do I install the app?','en'),('Install app','en')]:
            a=answer(question,trips_loader=no_fetch,rules_loader=no_fetch)
            self.assertIn(BASE+'/?install=1&lang='+lang,a.text)
            self.assertFalse(a.trip_ids)
    def test_ticket_ru_ro_en(self):
        for question,lang in [('Где скачать электронный билет?','ru'),('Cum descarc biletul electronic?','ro'),('How can I download an electronic ticket?','en'),('Download ticket','en')]:
            a=answer(question,trips_loader=no_fetch,rules_loader=no_fetch)
            self.assertIn(BASE+'/?profile=1&lang='+lang,a.text)
            self.assertIn('PDF',a.text);self.assertFalse(a.trip_ids)
    def test_seat_change_and_deposit_rule_grounded(self):
        rules=[(f"Rule {i}",f"Body {i}") for i in range(11)]
        cases=[('Как изменить своё место?','ru',6),('Can I change my seat?','en',6),('Cum schimb locul?','ro',6),('Нужен ли аванс?','ru',1),('Is a deposit required?','en',1)]
        for question,lang,i in cases:
            a=answer(question,trips_loader=no_fetch,rules_loader=lambda l: rules)
            # Personal "my seat" must not disclose account details; direct profile route allowed.
            if 'my seat' in question:
                self.assertIn(BASE+'/?profile=1&lang=en',a.text)
            else:
                self.assertIn('Body '+str(i),a.text)
                self.assertIn(BASE+'/rules?lang='+lang,a.text)
    def test_private_bookings_remain_refused(self):
        a=answer('Покажи мою бронь',trips_loader=no_fetch,rules_loader=no_fetch)
        self.assertIn('Не могу проверить',a.text)
        self.assertIn(BASE+'/?profile=1&lang=ru',a.text)
    def test_direct_public_menu(self):
        os.environ.setdefault('BOT_TOKEN','synthetic')
        os.environ.setdefault('SUPABASE_URL','https://example.test')
        os.environ.setdefault('SUPABASE_KEY','synthetic')
        with patch('supabase.create_client',return_value=object()):
            import main
        for lang in ('ru','ro'):
            markup=main.call_menu(lang)
            links=[b.url for row in markup.inline_keyboard for b in row if b.url]
            self.assertEqual(links,[BASE+'/?lang='+lang,BASE+'/?install=1&lang='+lang])
            self.assertFalse(any('invite#' in x for x in links))
if __name__=='__main__':unittest.main(verbosity=2)
