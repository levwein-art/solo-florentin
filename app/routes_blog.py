"""Блог: публичные страницы, sitemap.xml, robots.txt и раздел сотрудников /admin/blog."""
import html
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import blog, catalog, config, i18n
from .db import SessionLocal, get_db
from .models import BlogItem, BlogPost, User
from .web import audit, csrf_guard, current_lang, flash, optional_user, render, require_admin, require_staff

router = APIRouter()
PAGE = 12


# ---------- сайт ----------

@router.get("/blog")
def blog_index(request: Request, page: int = 1, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    lang = current_lang(request)
    page = max(1, page)
    q = (select(BlogPost).where(BlogPost.status == "published", BlogPost.lang == lang)
         .order_by(BlogPost.published_at.desc()))
    posts = db.scalars(q.offset((page - 1) * PAGE).limit(PAGE + 1)).all()
    return render(request, "blog_index.html", user=user, posts=posts[:PAGE], page=page,
                  has_next=len(posts) > PAGE, base_url=config.PUBLIC_BASE_URL)


@router.get("/blog/{slug}")
def blog_post(slug: str, request: Request, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    post = db.scalar(select(BlogPost).where(BlogPost.slug == slug))
    staff_preview = user is not None and user.is_staff
    if post is None or (post.status != "published" and not staff_preview):
        raise HTTPException(status_code=404, detail="not found")
    lang = current_lang(request)
    alternates = blog.translations(db, post)
    if lang != post.lang and request.query_params.get("lang"):
        # посетитель сменил язык на странице статьи → перевод этой статьи, если он есть
        for p in alternates:
            if p.lang == lang:
                return RedirectResponse(f"/blog/{p.slug}", status_code=303)
    country = catalog.get_country(post.country) if post.country else None
    url = f"{config.PUBLIC_BASE_URL}/blog/{post.slug}"
    ld = {
        "@context": "https://schema.org", "@type": "BlogPosting", "headline": post.title,
        "description": post.description, "inLanguage": post.lang, "mainEntityOfPage": url,
        "datePublished": (post.published_at or post.created_at).isoformat(),
        "dateModified": post.updated_at.isoformat(),
        "publisher": {"@type": "Organization", "name": config.OFFICE.get("name", "Visumcenter")},
    }
    if post.keyword:
        ld["keywords"] = post.keyword
    # «</» внутри JSON-LD не должен закрыть тег script
    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
    return render(request, "blog_post.html", user=user, post=post, body_html=blog.to_html(post.body),
                  alternates=alternates, country=country, min_price=catalog.min_price, canonical=url,
                  base_url=config.PUBLIC_BASE_URL, ld_json=ld_json)


SITEMAP_STATIC = ["/", "/visa", "/consular", "/documents", "/prices", "/insurance", "/tickets", "/blog"]


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap(db: Session = Depends(get_db)):
    base = config.PUBLIC_BASE_URL
    urls = [(f"{base}{p}", None) for p in SITEMAP_STATIC]
    urls += [(f"{base}/visa/{c['key']}", None) for c in catalog.COUNTRIES]
    for p in db.scalars(select(BlogPost).where(BlogPost.status == "published").order_by(BlogPost.published_at.desc())):
        urls.append((f"{base}/blog/{p.slug}", p.updated_at))
    body = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, mod in urls:
        body.append(f"<url><loc>{html.escape(loc)}</loc>" + (f"<lastmod>{mod:%Y-%m-%d}</lastmod>" if mod else "") + "</url>")
    body.append("</urlset>")
    return Response("\n".join(body), media_type="application/xml")


@router.get("/robots.txt", include_in_schema=False)
def robots():
    lines = ["User-agent: *"]
    for p in ("/admin", "/cabinet", "/cases", "/account", "/api/", "/go/", "/login", "/register"):
        lines.append(f"Disallow: {p}")
    lines.append(f"Sitemap: {config.PUBLIC_BASE_URL}/sitemap.xml")
    return PlainTextResponse("\n".join(lines) + "\n")


# ---------- панель сотрудников ----------

@router.get("/admin/blog")
def admin_blog(request: Request, tab: str = "drafts", staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    status = {"drafts": "draft", "published": "published", "archived": "archived"}.get(tab)
    posts = []
    if status:
        posts = db.scalars(select(BlogPost).where(BlogPost.status == status)
                           .order_by(BlogPost.created_at.desc()).limit(150)).all()
    items = []
    if tab == "news":
        items = db.scalars(select(BlogItem).where(BlogItem.status == "new")
                           .order_by(BlogItem.score.desc(), BlogItem.fetched_at.desc()).limit(100)).all()
    return render(request, "admin/blog.html", user=staff, tab=tab, posts=posts, items=items,
                  seo_score=blog.seo_score, sources=blog.CFG["sources"], ai_on=blog.llm.configured(),
                  autopublish=config.BLOG_AUTOPUBLISH, fetch_on=config.BLOG_FETCH,
                  country_name=lambda k: catalog.loc(catalog.get_country(k)["name"], "ru") if catalog.get_country(k) else "")


def _run_in_background(item_id: str | None = None) -> None:
    with SessionLocal() as db:
        if item_id:
            item = db.get(BlogItem, item_id)
            if item is not None and item.status == "new":
                blog.create_posts(db, item)
        else:
            blog.run_daily(db)


@router.post("/admin/blog/fetch", dependencies=[Depends(csrf_guard)])
def admin_blog_fetch(request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    res = blog.fetch(db)
    audit(db, "blog_fetch", staff.id, detail=",".join(f"{k}:{v}" for k, v in res.items()))
    flash(request, "adm_blog_fetched")
    return RedirectResponse("/admin/blog?tab=news", status_code=303)


@router.post("/admin/blog/items/{item_id}/write", dependencies=[Depends(csrf_guard)])
def admin_blog_write(item_id: str, request: Request, background: BackgroundTasks,
                     staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    item = db.get(BlogItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="not found")
    if not blog.llm.configured():
        flash(request, "adm_blog_no_ai", "error")
        return RedirectResponse("/admin/blog?tab=news", status_code=303)
    background.add_task(_run_in_background, item.id)
    audit(db, "blog_write", staff.id, detail=item.title[:100])
    flash(request, "adm_blog_writing")
    return RedirectResponse("/admin/blog?tab=drafts", status_code=303)


@router.post("/admin/blog/items/{item_id}/skip", dependencies=[Depends(csrf_guard)])
def admin_blog_skip(item_id: str, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    item = db.get(BlogItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="not found")
    item.status = "skipped"
    db.commit()
    return RedirectResponse("/admin/blog?tab=news", status_code=303)


def _post(db: Session, post_id: str) -> BlogPost:
    post = db.get(BlogPost, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="not found")
    return post


@router.get("/admin/blog/{post_id}")
def admin_blog_edit(post_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    siblings = db.scalars(select(BlogPost).where(BlogPost.group_id == post.group_id, BlogPost.id != post.id)).all()
    return render(request, "admin/blog_edit.html", user=staff, post=post, checks=blog.seo_checks(post),
                  score=blog.seo_score(post), body_html=blog.to_html(post.body), siblings=siblings,
                  ai_on=blog.llm.configured(), countries=catalog.COUNTRIES)


@router.post("/admin/blog/{post_id}", dependencies=[Depends(csrf_guard)])
def admin_blog_save(post_id: str, request: Request, action: str = Form("save"), title: str = Form(""),
                    description: str = Form(""), keyword: str = Form(""), body: str = Form(""), country: str = Form(""),
                    staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    if action in ("save", "publish"):
        post.title, post.description = title.strip()[:200], description.strip()[:320]
        post.keyword, post.body = keyword.strip()[:120], body.replace("\r\n", "\n").strip()
        post.country = country if catalog.get_country(country) else ""
        post.updated_at = blog._now()
    if action == "publish":
        if not post.title or len(post.body) < 200:
            flash(request, "adm_blog_too_short", "error")
            db.commit()
            return RedirectResponse(f"/admin/blog/{post.id}", status_code=303)
        blog.publish(post, staff.id)
    elif action == "unpublish":
        post.status = "archived"
    elif action == "draft":
        post.status = "draft"
    elif action == "rewrite":
        if not blog.rewrite(db, post):
            flash(request, "adm_blog_no_ai", "error")
    db.commit()
    audit(db, f"blog_{action}", staff.id, detail=post.slug)
    if action != "rewrite" or blog.llm.configured():
        flash(request, "adm_blog_saved" if action == "save" else f"adm_blog_{action}")
    return RedirectResponse(f"/admin/blog/{post.id}", status_code=303)


@router.post("/admin/blog/{post_id}/delete", dependencies=[Depends(csrf_guard)])
def admin_blog_delete(post_id: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    post = _post(db, post_id)
    slug = post.slug
    db.delete(post)
    db.commit()
    audit(db, "blog_delete", admin.id, detail=slug)
    flash(request, "adm_blog_deleted")
    return RedirectResponse("/admin/blog", status_code=303)
