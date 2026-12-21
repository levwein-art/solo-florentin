"""Раздел «Маркетинг» в панели: посты и карусели для Facebook, Instagram, Threads + публичные картинки для Meta."""
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog, config, imagegen, llm, marketing
from .db import SessionLocal, get_db
from .models import BlogPost, SocialPost, User
from .web import BERLIN, audit, csrf_guard, render, require_admin, require_staff

router = APIRouter()
TABS = {"drafts": ("draft",), "approved": ("approved",), "published": ("published",), "failed": ("failed",),
        "archived": ("archived",)}


def _msg(request: Request, text: str, kind: str = "ok") -> None:
    request.session["mk_flash"] = {"text": text, "kind": kind}


# ---------- картинки ----------

@router.get("/media/social/{token}/{n}.jpg", include_in_schema=False)
def public_image(token: str, n: int, db: Session = Depends(get_db)):
    """Отсюда Meta забирает картинки при публикации. Черновики и архив не отдаются."""
    post = db.scalar(select(SocialPost).where(SocialPost.media_token == token))
    if post is None or not marketing.is_public(post) or not 0 <= n < post.image_count:
        raise HTTPException(status_code=404, detail="not found")
    path = marketing.image_path(post, n)
    if not path.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/admin/marketing/{post_id}/slide/{n}.jpg", include_in_schema=False)
def admin_image(post_id: str, n: int, v: str = "", staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    path = marketing.image_path(post, n)
    if not 0 <= n < post.image_count or not path.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


# ---------- список ----------

@router.get("/admin/marketing")
def page(request: Request, tab: str = "drafts", staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    statuses = TABS.get(tab, TABS["drafts"])
    posts = db.scalars(select(SocialPost).where(SocialPost.status.in_(statuses))
                       .order_by(SocialPost.created_at.desc()).limit(100)).all()
    used = set(db.scalars(select(SocialPost.blog_post_id).where(SocialPost.blog_post_id.is_not(None))))
    articles = [p for p in db.scalars(select(BlogPost).where(BlogPost.status == "published")
                                      .order_by(BlogPost.published_at.desc()).limit(30)) if p.id not in used][:10]
    counts = {k: len(db.scalars(select(SocialPost.id).where(SocialPost.status.in_(v))).all()) for k, v in TABS.items()}
    return render(request, "admin/marketing.html", user=staff, tab=tab if tab in TABS else "drafts", posts=posts,
                  articles=articles, counts=counts, statuses=marketing.STATUSES, channels=marketing.CHANNELS,
                  ready={c: marketing.channel_ready(c) for c in marketing.CHANNELS}, ai_on=llm.configured(),
                  images_on=imagegen.configured(), live=config.MARKETING_LIVE, autodraft=config.MARKETING_AUTODRAFT,
                  get_channels=marketing.get_channels, countries=catalog.COUNTRIES,
                  mk_flash=request.session.pop("mk_flash", None))


def _bg_from_blog(post_id: str, user_id: str) -> None:
    with SessionLocal() as db:
        post = db.get(BlogPost, post_id)
        if post is not None:
            marketing.from_blog(db, post, user_id)


def _bg_from_topic(topic: str, lang: str, country: str, user_id: str) -> None:
    with SessionLocal() as db:
        marketing.from_topic(db, topic, lang, country, user_id)


@router.post("/admin/marketing/new", dependencies=[Depends(csrf_guard)])
def new_post(request: Request, background: BackgroundTasks, topic: str = Form(""), lang: str = Form("ru"),
             country: str = Form(""), blog_post_id: str = Form(""),
             staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    if blog_post_id:
        post = db.get(BlogPost, blog_post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="not found")
        background.add_task(_bg_from_blog, post.id, staff.id)
        audit(db, "marketing_new", staff.id, detail=f"blog:{post.slug}"[:120])
    else:
        if lang not in marketing.CTA or len(topic.strip()) < 5:
            _msg(request, "Напишите тему поста (хотя бы несколько слов).", "error")
            return RedirectResponse("/admin/marketing", status_code=303)
        background.add_task(_bg_from_topic, topic, lang, country if catalog.get_country(country) else "", staff.id)
        audit(db, "marketing_new", staff.id, detail=topic[:120])
    _msg(request, "Готовим черновик: текст и слайды появятся во вкладке «Черновики» через минуту."
         if llm.configured() else "Черновик создан без ИИ (ключ Claude не подключён): допишите слайды вручную.")
    return RedirectResponse("/admin/marketing", status_code=303)


def _bg_new_background(post_id: str) -> None:
    with SessionLocal() as db:
        post = db.get(SocialPost, post_id)
        if post is not None:
            post.has_background = True
            marketing.render(db, post, new_images=True)
            db.commit()


# ---------- один пост ----------

def _post(db: Session, post_id: str) -> SocialPost:
    post = db.get(SocialPost, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="not found")
    return post


def _local(d: datetime | None) -> str:
    if d is None:
        return ""
    d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    return d.astimezone(BERLIN).strftime("%Y-%m-%dT%H:%M")


@router.get("/admin/marketing/{post_id}")
def edit(post_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    return render(request, "admin/marketing_edit.html", user=staff, post=post, slides=marketing.get_slides(post),
                  max_slides=marketing.MAX_SLIDES, icons=marketing.slides.ICONS, channels=marketing.CHANNELS, selected=marketing.get_channels(post),
                  ready={c: marketing.channel_ready(c) for c in marketing.CHANNELS}, preview=marketing.preview(post),
                  results=marketing.get_results(post), statuses=marketing.STATUSES, live=config.MARKETING_LIVE,
                  images_on=imagegen.configured(), scheduled=_local(post.scheduled_at),
                  version=int(post.updated_at.timestamp()) if post.updated_at else 0,
                  mk_flash=request.session.pop("mk_flash", None))


@router.post("/admin/marketing/{post_id}", dependencies=[Depends(csrf_guard)])
async def save(post_id: str, request: Request, background: BackgroundTasks, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    form = await request.form()
    action = str(form.get("action", "save"))
    if post.status == "published" and action not in ("archive",):
        _msg(request, "Пост уже опубликован, его можно только убрать в архив.", "error")
        return RedirectResponse(f"/admin/marketing/{post.id}", status_code=303)
    if action in ("save", "approve", "background", "no_background", "add_slide"):
        items = []
        for i in range(marketing.MAX_SLIDES):
            if form.get(f"drop_{i}"):
                continue
            if f"title_{i}" not in form:
                continue
            items.append({k: str(form.get(f"{k}_{i}", "")) for k in marketing.SLIDE_KEYS}
                         | {"bullets": str(form.get(f"bullets_{i}", ""))})
        if action == "add_slide":
            items.insert(max(1, len(items) - 1), {"title": "Новый слайд", "bullets": ["Пункт"]})
        marketing.set_slides(post, items)
        post.caption = str(form.get("caption", "")).replace("\r\n", "\n").strip()[:2000]
        post.hashtags = str(form.get("hashtags", "")).strip()[:400]
        link = str(form.get("link", "")).strip()[:500]
        post.link = link if link.startswith(("https://", "http://")) or not link else post.link
        post.channels = ",".join(c for c in marketing.CHANNELS if form.get(f"ch_{c}"))
        raw = str(form.get("scheduled_at", "")).strip()
        try:
            post.scheduled_at = (datetime.fromisoformat(raw).replace(tzinfo=BERLIN).astimezone(timezone.utc)
                                 if raw else None)
        except ValueError:
            _msg(request, "Не понял дату публикации.", "error")
        if action == "no_background":
            marketing.drop_background(post)
        if action == "background":
            if imagegen.configured():  # генерация до минуты — не держим запрос
                background.add_task(_bg_new_background, post.id)
                _msg(request, "ИИ рисует картинки для слайдов, обновите страницу через 1–2 минуты.")
            else:
                _msg(request, "Google AI не подключён: картинки не сгенерированы (раздел «Подключения»).", "error")
        marketing.render(db, post)
        if post.status in ("approved", "failed") and action != "approve":
            post.status = "draft"  # после правки — снова на проверку
    if action == "approve":
        if not marketing.get_slides(post) or not marketing.get_channels(post):
            _msg(request, "Нужны хотя бы один слайд и одна соцсеть.", "error")
            db.commit()
            return RedirectResponse(f"/admin/marketing/{post.id}", status_code=303)
        post.status, post.approved_by, post.approved_at = "approved", staff.id, marketing._now()
        _msg(request, "Одобрено. " + ("Уйдёт в назначенное время." if post.scheduled_at and config.MARKETING_LIVE
                                      else "Нажмите «Опубликовать сейчас»." if config.MARKETING_LIVE
                                      else "Тестовый режим: в соцсети ничего не уйдёт."))
    elif action == "publish":
        if post.status not in ("approved", "failed"):
            _msg(request, "Сначала одобрите пост.", "error")
        else:
            res = marketing.publish(db, post)
            bad = [marketing.CHANNELS[c] for c, r in res.items() if not r.get("ok")]
            if not config.MARKETING_LIVE:
                _msg(request, "Тестовый режим: ничего не отправлено, ниже видно, что ушло бы в каждую сеть.")
            elif bad:
                _msg(request, f"Не получилось: {', '.join(bad)}. Подробности ниже.", "error")
            else:
                _msg(request, "Опубликовано.")
    elif action == "archive":
        post.status = "archived"
    elif action == "draft":
        post.status = "draft"
    elif action == "save":
        _msg(request, "Сохранено, слайды перерисованы.")
    db.commit()
    audit(db, f"marketing_{action}", staff.id, detail=post.id[:8])
    return RedirectResponse(f"/admin/marketing/{post.id}", status_code=303)


@router.post("/admin/marketing/{post_id}/delete", dependencies=[Depends(csrf_guard)])
def delete(post_id: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    marketing.delete_media(post)
    db.delete(post)
    db.commit()
    audit(db, "marketing_delete", admin.id, detail=post_id[:8])
    _msg(request, "Пост удалён.")
    return RedirectResponse("/admin/marketing", status_code=303)
