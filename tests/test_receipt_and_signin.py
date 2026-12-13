"""Receipt and prompt regression checks using no external network or real profiles."""
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from autofill import gforms, kobo
from autofill.flow import Bot
from autofill.structcache import StructCache
from autofill.vault import Vault

GVIEW = 'https://docs.google.com/forms/d/e/fixture_signin_00000/viewform'
GPOST = GVIEW.replace('/viewform', '/formResponse')
KPOST = 'https://kobo.invalid/submit'
GOK = '<div class="freebirdFormviewerViewResponseConfirmationMessage">تم الاستلام</div>'
NS = 'http://openrosa.org/http/response'
KOK = f'<OpenRosaResponse xmlns="{NS}"><message nature="submit_success">OK</message></OpenRosaResponse>'


@pytest.mark.parametrize('status,body,where,ok', [
    (200, GOK, GPOST, True),
    (200, 'Required answer missing', GPOST, False),
    (200, f'<form><input required>{GOK}</form>', GPOST, False),
    (200, '<!-- '+GOK+' -->', GPOST, False),
    (200, '<script>const fake = '+json.dumps(GOK)+'</script>', GPOST, False),
    (200, GOK, 'https://elsewhere.invalid/'+urlsplit(GPOST).path.lstrip('/'), False),
    (200, GOK, GPOST.replace('fixture_signin', 'another_formxx'), False),
    (500, GOK, GPOST, False),
])
def test_google_receipt(status, body, where, ok):
    calls = []
    def respond(req):
        calls.append(req)
        if str(req.url) != where:
            return httpx.Response(303, headers={'Location': where})
        return httpx.Response(status, text=body)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        f = gforms.Form('Synthetic', GPOST, [])
        assert gforms.submit(client, f, {1:'test'}) is ok
    assert [str(r.url) for r in calls if r.method == 'POST'] == [GPOST]


@pytest.mark.parametrize('status,body,ok', [
    (201, KOK, True), (202, KOK, True), (200, KOK, False),
    (201, KOK.replace('submit_success', 'submit_error'), False),
    (201, KOK.replace('submit_success', 'processing_failure'), False),
    (201, KOK.replace(' nature="submit_success"', ''), True),
    (201, '<html>invalid answers</html>', False),
    (201, '<OpenRosaResponse/>', False),
    (201, '<OpenRosaResponse', False), (500, KOK, False),
])
def test_kobo_receipt(status, body, ok):
    def respond(req):
        assert req.method == 'POST' and str(req.url) == KPOST
        return httpx.Response(status, text=body)
    f = kobo.KoboForm('Synthetic', KPOST, [], instance_xml='<data/>')
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert kobo.submit(client, f, {}, allow_real=True) is ok


@pytest.mark.parametrize('kind', ['google', 'kobo', 'web'])
def test_http_200_error_is_not_announced_as_success(kind, tmp_path):
    from autofill.webforms import WebForm
    common = ('Synthetic', {'google':GPOST,'kobo':KPOST,'web':'https://school.invalid/submit'}[kind],
              [gforms.Field('الاسم الثلاثي','short',1,True)])
    form = (gforms.Form(*common) if kind == 'google' else
            kobo.KoboForm(*common, instance_xml='<data><name/></data>', refs={1:'/data/name'}) if kind == 'kobo' else
            WebForm(*common, names={1:'name'}))
    calls = []
    def respond(req):
        calls.append(req)
        return httpx.Response(200, text='<html>Invalid answer</html>')
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        bot = Bot(Vault(str(tmp_path/'vault'),Vault.new_key()),client)
        bot.v.put(1,{'full_name':'معلم وهمي'})
        assert 'نعم' in bot._preview(1,'ignored',_form=form)
        bot.handle(1,'تمام')
        assert calls == []
        msg = bot.handle(1,'نعم')
        assert len(calls) == 1 and '✅' not in msg and 'ما قدرت أتأكد' in msg
        assert 'قبل ما تعيد الإرسال' in msg
        bot.handle(1,'نعم')
        assert len(calls) == 1


@pytest.mark.parametrize('lane', ['signin', 'enketo'])
def test_all_prefill_confirmations_are_link_only(lane,tmp_path):
    name = 'معلم وهمي'
    fields = [gforms.Field('الاسم الثلاثي','short',1,True),gforms.Field('ملاحظة تجريبية','short',2,False)]
    base = gforms.Form('Synthetic',GPOST,fields)
    cache = StructCache(str(tmp_path/'cache'))
    fid = gforms.form_id(GVIEW)
    cache.put(fid,base)
    form = (cache.get(fid) if lane == 'signin' else
            kobo.KoboForm('Synthetic',KPOST,fields,refs={1:'/data/name',2:'/data/note'},view_url='https://enketo.invalid/x/Test'))
    calls = []
    def network(req):
        calls.append(req)
        raise AssertionError('unexpected network')
    with httpx.Client(transport=httpx.MockTransport(network)) as client:
        bot = Bot(Vault(str(tmp_path/'vault'),Vault.new_key()),client)
        bot.v.put(1,{'full_name':name})
        def check(msg):
            assert 'رابطاً معبّأ' in msg and 'بنفسك' in msg and 'نعم» للإرسال' not in msg
        check(bot._preview(1,'ignored',_form=form))
        check(bot.handle(1,'تمام'))
        bot.state.pop(1)
        form.fields[1].required = True
        assert 'ملاحظة تجريبية' in bot._preview(1,'ignored',_form=form)
        check(bot.handle(1,'جواب تجريبي'))
        check(bot.handle(1,'احفظ الكل'))
        bot.handle(1,'احفظ')
        check(bot.handle(1,'تخطي'))
        reply = bot.handle(1,'نعم')
        assert 'بنفسك' in reply and not calls
        link = reply.splitlines()[-1]
        assert any(name in v for v in parse_qs(urlsplit(link).query).values())
