import uuid
from datetime import datetime, timezone

import json

from sqlalchemy import JSON, Boolean, false, true, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

STATUSES = ["draft", "collecting", "review", "needs_info", "submitted", "done", "cancelled"]
# Клиент может править анкету и документы только в этих статусах.
EDITABLE_STATUSES = ("draft", "collecting", "needs_info")
# Статусы, которые выставляет сотрудник. draft/collecting выставляются только действиями клиента.
OPERATOR_STATUSES = ("review", "needs_info", "submitted", "done", "cancelled")
# Открытые дела, которые ждут работы офиса.
QUEUE_STATUSES = ("review", "needs_info", "submitted")

ROLES = ("client", "operator", "admin")
STAFF_ROLES = ("operator", "admin")


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


ENC_MARK = "_enc"


class EncryptedJSON(TypeDecorator):
    """JSON, который лежит в базе зашифрованным (Fernet, ключ FILE_ENCRYPTION_KEY): {"_enc": "<токен>"}.
    Приложение видит обычный dict. Старые незашифрованные записи читаются как есть и шифруются
    при следующем сохранении (или командой python -m app.manage encrypt-data)."""
    impl = JSON
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        from .files import _fernet
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        return {ENC_MARK: _fernet().encrypt(raw).decode()}

    def process_result_value(self, value, dialect):
        if isinstance(value, dict) and set(value) == {ENC_MARK}:
            from .files import _fernet
            return json.loads(_fernet().decrypt(value[ENC_MARK].encode()))
        return value


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(200), default="")
    lang: Mapped[str] = mapped_column(String(5), default="de")
    # client | operator | admin (суперадмин: всё, что оператор, плюс сотрудники и журнал)
    role: Mapped[str] = mapped_column(String(16), default="client", server_default="client")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Версия сессий: +1 выкидывает человека со всех устройств (смена роли, отключение, «выйти везде»,
    # позже смена пароля и 2FA). Номер лежит в подписанной cookie и сверяется при каждом запросе.
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Напоминания по делам ещё и письмом (в кабинете они приходят всегда). Клиент выключает в «Аккаунте».
    email_reminders: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    cases: Mapped[list["Case"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="Case.user_id"
    )

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class Case(Base):
    """Дело клиента по одной услуге. Все данные, чат и документы привязаны к case_id."""

    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    service_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # анкета: имена, даты рождения, номера паспортов, родственники — в базе только зашифрованной
    answers: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    # Выбранный вариант срочности и цена на момент заказа (евро, со сборами); None — цена по запросу.
    option_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    price_eur: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Общий номер заказа для нескольких путешественников одной поездки.
    order_ref: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    assigned_to: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Документ-сервис: черновик текста (Markdown) и его состояние: "" | generating | ready | failed
    draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_state: Mapped[str] = mapped_column(String(16), default="", server_default="")
    # Чат дела: True — клиент общается с сотрудником, бот молчит. Отметки «прочитано» для значков новых сообщений.
    chat_with_staff: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    client_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    staff_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Подача в организацию: номер заявки, сбор, даты подачи/решения/напоминания, запись на приём (см. app/submission.py)
    submission: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Путь паспорта по каждому путешественнику, как в Reiseauftrag (см. app/tracking.py)
    tracking: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Напоминания клиенту (app/reminders.py): {"sent": {ключ: {"on": "2026-12-20", "n": 1}}, "off": true}
    reminders: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # HMAC хвоста телефона из анкеты: найти дело по номеру звонящего без расшифровки анкет (app/journey.py)
    phone_key: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    user: Mapped[User] = relationship(back_populates="cases", foreign_keys=[user_id])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assigned_to])
    notes: Mapped[list["CaseNote"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="CaseNote.id"
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="Message.id"
    )
    documents: Mapped[list["Document"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="Document.created_at"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    # user — клиент, assistant — ИИ-помощник, staff — сотрудник, system — уведомление (статус, проверка документа)
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    doc_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # вложение: документ этого дела
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    case: Mapped[Case] = relationship(back_populates="messages")
    author: Mapped[User | None] = relationship()


DELIVERABLE_KIND = "deliverable"  # готовый результат от нас (например, DOCX бизнес-плана); клиент не может удалить
CHAT_KIND = "chat"  # файл из чата, тип которого ещё не определён (ИИ или сотрудник назначит)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(80))
    content_type: Mapped[str] = mapped_column(String(50))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    # Решение сотрудника: "" | accepted | rejected (+ причина для клиента)
    review: Mapped[str] = mapped_column(String(16), default="", server_default="")
    review_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Проверка ИИ: "" | pending | ok | warn | skipped (+ короткий итог)
    ai_status: Mapped[str] = mapped_column(String(16), default="", server_default="")
    ai_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    case: Mapped[Case] = relationship(back_populates="documents")


class CaseNote(Base):
    """Заметка сотрудника по делу. to_client=True — сообщение клиенту (видно в кабинете), иначе внутренняя."""

    __tablename__ = "case_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    to_client: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    case: Mapped[Case] = relationship(back_populates="notes")
    author: Mapped[User | None] = relationship()


class AuditLog(Base):
    """Журнал действий без персональных данных: только id и тип события."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    case_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60))
    # Короткая деталь без ПД, например "review->needs_info" или id сотрудника.
    detail: Mapped[str] = mapped_column(String(120), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


CONVERSATION_STATUSES = ("bot", "waiting", "operator", "closed")


class Conversation(Base):
    """Диалог с клиентом в одном канале. web — виджет на сайте (привязан к сессии браузера,
    а после входа и к пользователю), whatsapp — номер клиента в WhatsApp.
    status: bot — отвечает бот; waiting — клиент позвал сотрудника; operator — ведёт сотрудник; closed."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    channel: Mapped[str] = mapped_column(String(16), index=True)
    wa_id: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    contact_name: Mapped[str] = mapped_column(String(120), default="")
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="bot", index=True)
    assigned_to: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    lang: Mapped[str] = mapped_column(String(5), default="de")
    unread: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    user: Mapped[User | None] = relationship(foreign_keys=[user_id])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assigned_to])
    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="ChatMessage.id"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # client | bot | operator | system
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # id сообщения в WhatsApp: Meta может прислать одно событие дважды
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
    author: Mapped[User | None] = relationship()


class InsuranceClick(Base):
    """Переход клиента к страховщику по партнёрской ссылке: для сверки комиссии. Без персональных данных, кроме user_id."""
    __tablename__ = "insurance_clicks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    offer_key: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str] = mapped_column(String(32), default="")
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ExtToken(Base):
    """Ключ расширения Chrome сотрудника. Храним только SHA-256 ключа; сам ключ показывается один раз."""
    __tablename__ = "ext_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(80), default="")
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship()

class VoucherHotel(Base):
    __tablename__ = "voucher_hotels"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    city: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(160))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Гостиницы из старой базы Reiseauftrag приходят непроверенными: сотрудник сверяет адрес и включает
    verified: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    uses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # сколько поездок было в Reiseauftrag


class VoucherPartner(Base):
    """Российская принимающая организация, на бланке которой печатается ваучер (как в Reiseauftrag:
    Expo-Tour, Proteus, Multi Visa, ARCO). Нумерация ваучеров у каждого партнёра своя."""
    __tablename__ = "voucher_partners"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    reference: Mapped[str] = mapped_column(String(20), default="", server_default="")  # РТО / референс
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    template: Mapped[str | None] = mapped_column(Text, nullable=True)  # PDF-бланк, зашифрован ключом файлов
    template_name: Mapped[str] = mapped_column(String(120), default="", server_default="")


class Voucher(Base):
    __tablename__ = "vouchers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    hotel_id: Mapped[str] = mapped_column(ForeignKey("voucher_hotels.id"))
    partner_id: Mapped[str | None] = mapped_column(ForeignKey("voucher_partners.id"), nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    digest: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[str] = mapped_column(Text)
    number: Mapped[str | None] = mapped_column(String(64), unique=True)
    encrypted_pdf: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class VoucherStay(Base):
    """Этап маршрута ваучера: гостиница и даты. У однодневного маршрута один этап; Voucher.hotel_id — первая гостиница."""
    __tablename__ = "voucher_stays"
    voucher_id: Mapped[str] = mapped_column(ForeignKey("vouchers.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    hotel_id: Mapped[str] = mapped_column(ForeignKey("voucher_hotels.id"))
    date_to: Mapped[str] = mapped_column(String(10))  # дата выезда из этой гостиницы (ISO); въезд = выезд предыдущего этапа


class VoucherMember(Base):
    __tablename__ = "voucher_members"
    voucher_id: Mapped[str] = mapped_column(ForeignKey("vouchers.id"), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), primary_key=True)
    active_case: Mapped[str | None] = mapped_column(String(32), unique=True)
    number: Mapped[str | None] = mapped_column(String(40), nullable=True)  # номер на бланке партнёра (у каждого туриста свой)


class StaffTask(Base):
    """Шаг, который может сделать только человек: капча, вход, оплата, финальное «Отправить» на портале.
    Создаётся расширением (или будущей серверной автоматизацией), показывается в панели и уходит уведомлением."""
    __tablename__ = "staff_tasks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    note: Mapped[str] = mapped_column(String(300), default="", server_default="")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    done_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    case: Mapped["Case"] = relationship()


class PhoneCall(Base):
    """Звонок с IP-телефонии офиса (Webex Calling). Одна запись на callId провайдера, обновляется по событиям.
    Пропущенный входящий превращается в «перезвонить»; срочный сразу уходит сотруднику уведомлением."""
    __tablename__ = "phone_calls"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(20), default="webex")
    external_id: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    direction: Mapped[str] = mapped_column(String(10), default="in")  # in | out
    line: Mapped[str] = mapped_column(String(200), default="", server_default="")  # чей аппарат/пользователь Webex
    remote_number: Mapped[str] = mapped_column(String(40), default="", server_default="")
    remote_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    state: Mapped[str] = mapped_column(String(20), default="", server_default="")
    urgent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    missed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"), nullable=True, index=True)
    # Клиент, найденный по номеру (app/journey.py); дела может ещё не быть (клиент писал только в WhatsApp)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    callback_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    callback_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class AppSetting(Base):
    """Ключи подключений, введённые суперадмином в панели (значение зашифровано Fernet)."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class RetainedRecord(Base):
    """Обезличенная ссылка на оплату удалённого клиента (номер платежа Stripe, заказ, сумма, номера ваучеров),
    без имени и адреса. Счёт и платёж хранятся в Stripe. Запись заблокирована (DSGVO Art. 18): в работе не
    используется, удаляется автоматически после delete_after (app/retention.py). Содержимое зашифровано."""
    __tablename__ = "retained_records"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(20))  # payment | order | voucher
    reference: Mapped[str] = mapped_column(String(80), default="")  # номер заказа / платежа / ваучера
    data: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    legal_basis: Mapped[str] = mapped_column(String(120), default="")
    delete_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class BlogItem(Base):
    """Новость из внешней ленты (services/_blog.yaml). Храним только заголовок, короткую выжимку и ссылку."""
    __tablename__ = "blog_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    source: Mapped[str] = mapped_column(String(40), index=True)
    source_name: Mapped[str] = mapped_column(String(120), default="")  # издание (у Google News — настоящий автор)
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    title: Mapped[str] = mapped_column(String(400), default="")
    summary: Mapped[str] = mapped_column(Text, default="")  # выжимка (несколько предложений), не полный текст
    lang: Mapped[str] = mapped_column(String(5), default="de")
    country: Mapped[str] = mapped_column(String(40), default="")  # ключ страны из каталога, если узнали
    score: Mapped[int] = mapped_column(Integer, default=0)
    # new — ждёт; used — по ней написана статья; skipped — сотрудник или система отказались
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class BlogPost(Base):
    """Статья блога на одном языке. Переводы одной статьи связаны group_id (для hreflang)."""
    __tablename__ = "blog_posts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    group_id: Mapped[str] = mapped_column(String(32), index=True, default=_uuid)
    lang: Mapped[str] = mapped_column(String(5), index=True)
    slug: Mapped[str] = mapped_column(String(140), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(String(320), default="")  # meta description
    keyword: Mapped[str] = mapped_column(String(120), default="")  # главный поисковый запрос статьи
    body: Mapped[str] = mapped_column(Text, default="")  # упрощённый Markdown (см. blog.to_html)
    country: Mapped[str] = mapped_column(String(40), default="")
    source_name: Mapped[str] = mapped_column(String(120), default="")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    item_id: Mapped[str | None] = mapped_column(ForeignKey("blog_items.id", ondelete="SET NULL"), nullable=True)
    # draft — ждёт проверки; published — на сайте; archived — снята
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    published_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SocialPost(Base):
    """Пост для соцсетей (карусель или одна картинка) на одном языке. Слайды рисуются в DATA_DIR/social/<id>/.
    draft — ждёт проверки; approved — одобрен сотрудником (уйдёт сразу или по scheduled_at, если включён рабочий
    режим); published — ушёл во все выбранные сети; failed — в какую-то сеть не ушёл (повтор только туда); archived."""
    __tablename__ = "social_posts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    lang: Mapped[str] = mapped_column(String(5), default="ru", index=True)
    topic: Mapped[str] = mapped_column(String(200), default="")
    slides: Mapped[str] = mapped_column(Text, default="[]")  # JSON: [{"title": "...", "text": "..."}]
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[str] = mapped_column(String(400), default="")
    country: Mapped[str] = mapped_column(String(40), default="")  # тема картинок и цена на последнем слайде
    link: Mapped[str] = mapped_column(String(500), default="")  # куда ведём: статья блога или страница услуги
    channels: Mapped[str] = mapped_column(String(80), default="facebook,instagram,threads")
    image_prompt: Mapped[str] = mapped_column(Text, default="")
    has_background: Mapped[bool] = mapped_column(Boolean, default=False)  # есть фон от ИИ (bg.png)
    image_count: Mapped[int] = mapped_column(Integer, default=0)  # сколько слайдов нарисовано
    media_token: Mapped[str] = mapped_column(String(40), unique=True, index=True, default=_uuid)  # для публичных URL
    blog_post_id: Mapped[str | None] = mapped_column(ForeignKey("blog_posts.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    results: Mapped[str] = mapped_column(Text, default="{}")  # JSON: {канал: {ok, id, error, test, at}}
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MetaConnection(Base):
    """Вход через Facebook или Threads в демо-приложении meta.soloflorentin.de (для проверки Meta и для владельца).
    Токены и список страниц лежат в data зашифрованными. Удаляется по кнопке, по запросу Meta (data deletion callback)
    и при отзыве доступа (deauthorize)."""
    __tablename__ = "meta_connections"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(12), index=True)  # facebook | threads
    external_id: Mapped[str] = mapped_column(String(64), index=True)  # app-scoped user id
    name: Mapped[str] = mapped_column(String(200), default="")
    data: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MetaDeletion(Base):
    """Запрос на удаление данных от Meta: код подтверждения и статус для страницы проверки."""
    __tablename__ = "meta_deletions"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(64), default="")
    removed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class TrainingRecording(Base):
    """Запись работы сотрудника (Windows «Запись действий», psr.exe) по одному заказу — для обучения расширения и бота.
    Оригинал (со снимками экрана и данными клиентов) хранится зашифрованным и удаляется через TRAINING_KEEP_DAYS.
    В steps — только шаги без личных данных (app/training.py); их и видит ИИ."""
    __tablename__ = "training_recordings"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200), default="")
    service_key: Mapped[str] = mapped_column(String(64), default="", server_default="", index=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="SET NULL"), nullable=True, index=True)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    stored_name: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None — оригинал уже удалён
    size: Mapped[int] = mapped_column(Integer, default=0)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    analysis: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class TrainingPlaybook(Base):
    """Инструкция по услуге, собранная ИИ из нескольких записей: порядок действий, поля и откуда данные."""
    __tablename__ = "training_playbooks"
    service_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    body: Mapped[str] = mapped_column(Text, default="")
    recordings: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
