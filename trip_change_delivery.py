"""Review-only bounded delivery job. Provider acceptance != delivery/read.
No actual recipient can be supplied by caller: SQL reserves exact recipient.
Unknown provider outcome is terminal for automated sends (manual review).
"""
import asyncio
import re
from telegram.error import Forbidden, RetryAfter, BadRequest

ACCOUNT = "https://piligrim-md.ratedabode64.chatgpt.site/?profile=1&lang="

def clean(value, limit=400):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", value).strip()[:limit]

def message(item):
    lang = item.get("language")
    if lang not in ("ru", "ro", "en"):
        raise ValueError("unknown notice language")
    lang = {"ru":0,"ro":1,"en":2}[lang]
    tr=lambda a,b,c:(a,b,c)[lang]
    locale=("ru","ro","en")[lang]
    title=clean(item.get("title"),300)
    if not title:
        raise ValueError("missing title")
    d=item.get("changed")
    if not isinstance(d,dict) or not d:
        raise ValueError("missing changes")
    lines=["PILIGRIM MD · "+tr("Важное изменение поездки","Modificare importantă a excursiei","Important trip change"),title]
    if d.get("cancelled") is True:
        lines.append(tr("Поездка отменена организатором. Не приезжайте к месту сбора. По вопросам возврата свяжитесь с PILIGRIM MD.","Excursia a fost anulată de organizator. Nu veniți la punctul de întâlnire. Pentru rambursare, contactați PILIGRIM MD.","The organiser has cancelled the trip. Do not travel to the meeting point. Contact PILIGRIM MD about refunds."))
    if d.get("unpublished") is True:
        lines.append(tr("Поездка снята с публикации; уточните её статус у организатора.","Excursia a fost retrasă din catalog; verificați statutul cu organizatorul.","The trip was removed from the catalogue; confirm its status with the organiser."))
    for key, labels, pattern in (("date",("Дата","Data","Date"),r"\d{4}-\d{2}-\d{2}"),("time",("Время","Ora","Time"),r"\d{2}:\d{2}(?::\d{2})?")):
        if key in d:
            a=d[key]
            if not isinstance(a,list) or len(a)!=2: raise ValueError("invalid schedule")
            def fmt(v):
                if v is None: return tr("уточняется","în curs de confirmare","to be confirmed")
                if not isinstance(v,str) or not re.fullmatch(pattern,v): raise ValueError("invalid schedule")
                return v[:5] if key=="time" else v
            lines.append(labels[lang]+": "+fmt(a[0])+" → "+fmt(a[1]))
    if "meeting" in d:
        vals=d["meeting"]
        if not isinstance(vals,list) or len(vals)!=2: raise ValueError("invalid meeting")
        lines.append(tr("Новое место сбора: ","Noul punct de întâlnire: ","New meeting point: ")+(clean(vals[1],500) or tr("уточните у организатора","confirmați cu organizatorul","confirm with the organiser")))
    if d.get("routeChanged") is True or d.get("programChanged") is True:
        lines.append(tr("Маршрут или программа изменились. Уточните актуальную программу у организатора.","Traseul sau programul s-a modificat. Verificați programul actual cu organizatorul.","The route or programme has changed. Check the current programme with the organiser."))
    schedule=d.get("currentSchedule")
    if isinstance(schedule,dict) and not d.get("cancelled"):
        date=clean(schedule.get("date"),10);when=clean(schedule.get("time"),5);meeting=clean(schedule.get("meeting"),500)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):
            lines.append(tr("Актуальные данные на момент изменения: ","Date actualizate la momentul modificării: ","Schedule as of this change: ")+date+(" "+when if re.fullmatch(r"\d{2}:\d{2}",when) else "")+(" · "+meeting if meeting else ""))
    lines.append(tr("Проверьте актуальную информацию и нажмите «Ознакомлен(а)» в личном кабинете. Это не согласие на изменение договора.","Verificați informația actuală și apăsați «Am luat la cunoștință» în cont. Aceasta nu înseamnă acceptarea modificării contractului.","Review the current details and select ‘I acknowledge’ in your account. This is not acceptance of a contract change."))
    if not d.get('cancelled') and not d.get('unpublished') and isinstance(item.get('tripId'),int) and item['tripId']>0:
        lines.append('https://piligrim-md.ratedabode64.chatgpt.site/?trip='+str(item['tripId'])+'&lang='+locale)
    lines.append(ACCOUNT+locale)
    return "\n".join(lines)

class NotAttempted(Exception): pass
class DefinitiveRefusal(Exception): pass

async def run_due(rpc, bot, email_send=None, limit=50, timeout=18):
    """An accepted reply from Telegram/SMTP is provider acceptance only.
    Rate-limit and known pre-send unconfigured transport can retry; ambiguous outcome never automatically repeats.
    """
    accepted=unknown=failed=retry=skipped=0
    end=asyncio.get_running_loop().time()+timeout
    for _ in range(limit):
        if asyncio.get_running_loop().time()>=end: break
        task=await rpc("reserve_next")
        if not task: break
        if task.get("skipped"):
            skipped+=1
            continue
        lease=task.get("lease")
        if not isinstance(lease,str) or not re.fullmatch(r"[0-9a-f-]{36}",lease): raise ValueError("invalid lease")
        state,reason="unknown","uncertain"
        retry_after=None
        try:
            text=message(task)
            if task["channel"]=="telegram":
                dest=task["destination"]
                if not isinstance(dest,int) or isinstance(dest,bool) or dest<=0: raise NotAttempted()
                await bot.send_message(chat_id=dest,text=text,disable_web_page_preview=True,protect_content=True)
            elif task["channel"]=="email":
                address=task["destination"]
                if email_send is None or not isinstance(address,str) or len(address)>320 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",address): raise NotAttempted()
                # Adapter must raise DefinitiveRefusal for known not accepted, not for ambiguous timeout.
                await email_send(address,text)
            else: raise NotAttempted()
            state,reason="accepted","provider_accepted"
        except RetryAfter as exc:
            state,reason="retry","rate_limit"
            retry_after=int(exc.retry_after.total_seconds() if hasattr(exc.retry_after,'total_seconds') else exc.retry_after)
        except (Forbidden,BadRequest,DefinitiveRefusal):
            state,reason="failed","rejected"
        except (NotAttempted,ValueError):
            state,reason="retry","not_attempted"
        except asyncio.CancelledError:
            # reservation remains occupied, expires in staff UI as unknown, never auto-resends.
            raise
        except Exception:
            state,reason="unknown","uncertain"
        # If finish fails, SQL reservation stays terminal/unknown. Never repeat due to ack failure.
        acknowledged=await rpc("finish",lease=lease,state=state,reason=reason,**({"retryAfterSeconds":retry_after} if retry_after is not None else {}))
        if acknowledged is not True: raise RuntimeError("outcome persistence unavailable")
        if state=="accepted": accepted+=1
        elif state=="unknown": unknown+=1
        elif state=="failed": failed+=1
        else: retry+=1
    return {"providerAccepted":accepted,"unknown":unknown,"failed":failed,"retry":retry,"skipped":skipped}
