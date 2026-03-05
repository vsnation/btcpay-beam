from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
import re


# ── Enums ──

class InvoiceStatus(str, Enum):
    New = "New"
    Processing = "Processing"
    Expired = "Expired"
    Invalid = "Invalid"
    Settled = "Settled"


class SpeedPolicy(str, Enum):
    HighSpeed = "HighSpeed"          # 0 confirmations
    MediumSpeed = "MediumSpeed"      # 2 confirmations
    LowMediumSpeed = "LowMediumSpeed"  # 4 confirmations
    LowSpeed = "LowSpeed"           # 6 confirmations


class PayoutStatus(str, Enum):
    AwaitingApproval = "AwaitingApproval"
    AwaitingPayment = "AwaitingPayment"
    InProgress = "InProgress"
    Completed = "Completed"
    Cancelled = "Cancelled"


class PaymentRequestStatus(str, Enum):
    Pending = "Pending"
    Completed = "Completed"
    Expired = "Expired"


class WebhookEventType(str, Enum):
    InvoiceCreated = "InvoiceCreated"
    InvoiceReceivedPayment = "InvoiceReceivedPayment"
    InvoiceProcessing = "InvoiceProcessing"
    InvoiceExpired = "InvoiceExpired"
    InvoiceSettled = "InvoiceSettled"
    InvoiceInvalid = "InvoiceInvalid"
    InvoicePaymentSettled = "InvoicePaymentSettled"
    PaymentRequestCreated = "PaymentRequestCreated"
    PaymentRequestStatusChanged = "PaymentRequestStatusChanged"
    PayoutCreated = "PayoutCreated"
    PayoutApproved = "PayoutApproved"
    PayoutCompleted = "PayoutCompleted"


# ── Users ──

class CreateUserRequest(BaseModel):
    email: str
    password: str = Field(min_length=6)

class LoginRequest(BaseModel):
    email: str
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    created: datetime
    roles: List[str] = []


# ── API Keys ──

class CreateApiKeyRequest(BaseModel):
    label: Optional[str] = None
    permissions: List[str] = ["btcpay.store.canviewinvoices", "btcpay.store.cancreateinvoice"]

class ApiKeyResponse(BaseModel):
    apiKey: str
    label: Optional[str] = None
    permissions: List[str] = []
    created: datetime


# ── Stores ──

class CreateStoreRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    defaultPaymentMethod: str = "BEAM"
    speedPolicy: SpeedPolicy = SpeedPolicy.MediumSpeed
    networkFeeMode: str = "Always"

class UpdateStoreRequest(BaseModel):
    name: Optional[str] = None
    speedPolicy: Optional[SpeedPolicy] = None
    invoiceExpiration: Optional[int] = None
    networkFeeMode: Optional[str] = None
    customLogo: Optional[str] = None
    customCSS: Optional[str] = None

class StoreResponse(BaseModel):
    id: str
    name: str
    defaultPaymentMethod: str = "BEAM"
    speedPolicy: str = "MediumSpeed"
    invoiceExpiration: int = 900
    networkFeeMode: str = "Always"
    customLogo: Optional[str] = None
    customCSS: Optional[str] = None
    created: datetime


# ── Invoices ──

class InvoiceCheckout(BaseModel):
    speedPolicy: Optional[SpeedPolicy] = None
    expirationMinutes: Optional[int] = None
    paymentTolerance: Optional[float] = Field(default=0.0, ge=0, le=100)
    redirectUrl: Optional[str] = None
    redirectAutomatically: bool = False
    defaultLanguage: Optional[str] = "en"

class CreateInvoiceRequest(BaseModel):
    amount: float = Field(gt=0)
    currency: str = "BEAM"
    metadata: Optional[Dict[str, Any]] = None
    checkout: Optional[InvoiceCheckout] = None
    orderId: Optional[str] = None
    itemDesc: Optional[str] = None
    notificationUrl: Optional[str] = None

class MarkInvoiceRequest(BaseModel):
    status: InvoiceStatus

class InvoicePaymentMethodData(BaseModel):
    paymentMethod: str = "BEAM"
    destination: str
    amount: str
    rate: Optional[float] = None
    amountPaid: str = "0"
    totalPaid: str = "0"
    networkFee: str = "0"
    payments: List[Dict[str, Any]] = []

class InvoiceResponse(BaseModel):
    id: str
    storeId: str
    amount: float
    currency: str
    status: str
    orderId: Optional[str] = None
    itemDesc: Optional[str] = None
    checkoutLink: str
    checkoutAddress: str
    amountDue: str
    amountPaid: str = "0"
    rate: Optional[float] = None
    metadata: Optional[Dict[str, Any]] = None
    checkout: Optional[Dict[str, Any]] = None
    createdTime: datetime
    expirationTime: datetime
    monitoringExpiration: Optional[datetime] = None


# ── Webhooks ──

class CreateWebhookRequest(BaseModel):
    url: str
    events: List[str] = []
    secret: Optional[str] = None
    enabled: bool = True
    automaticRedelivery: bool = True

class UpdateWebhookRequest(BaseModel):
    url: Optional[str] = None
    events: Optional[List[str]] = None
    secret: Optional[str] = None
    enabled: Optional[bool] = None
    automaticRedelivery: Optional[bool] = None

class WebhookResponse(BaseModel):
    id: str
    storeId: str
    url: str
    events: List[str] = []
    enabled: bool = True
    automaticRedelivery: bool = True
    created: datetime


# ── Payment Requests ──

class CreatePaymentRequestRequest(BaseModel):
    title: str
    amount: float = Field(gt=0)
    currency: str = "BEAM"
    description: Optional[str] = None
    expiryDate: Optional[datetime] = None
    email: Optional[str] = None
    allowCustomPaymentAmounts: bool = False

class PaymentRequestResponse(BaseModel):
    id: str
    storeId: str
    title: str
    amount: float
    currency: str
    status: str
    description: Optional[str] = None
    expiryDate: Optional[datetime] = None
    createdTime: datetime


# ── Pull Payments ──

class CreatePullPaymentRequest(BaseModel):
    name: str
    amount: float = Field(gt=0)
    currency: str = "BEAM"
    period: Optional[int] = None
    startsAt: Optional[datetime] = None
    expiresAt: Optional[datetime] = None
    autoApproveClaims: bool = False

class CreatePayoutRequest(BaseModel):
    destination: str
    amount: float = Field(gt=0)

    @field_validator("destination")
    @classmethod
    def validate_beam_address(cls, v):
        if not re.match(r"^[a-f0-9]{64,128}$", v.lower()):
            raise ValueError("Invalid Beam address format")
        return v

class PullPaymentResponse(BaseModel):
    id: str
    storeId: str
    name: str
    amount: float
    currency: str
    period: Optional[int] = None
    startsAt: Optional[datetime] = None
    expiresAt: Optional[datetime] = None
    autoApproveClaims: bool = False
    created: datetime

class PayoutResponse(BaseModel):
    id: str
    pullPaymentId: str
    destination: str
    amount: float
    status: str
    createdTime: datetime
    paymentTxId: Optional[str] = None


# ── Wallet ──

class WalletSendRequest(BaseModel):
    destination: str
    amount: float = Field(gt=0)
    assetId: int = 0
    comment: Optional[str] = None

    @field_validator("destination")
    @classmethod
    def validate_beam_address(cls, v):
        if not re.match(r"^[a-f0-9]{64,128}$", v.lower()):
            raise ValueError("Invalid Beam address format")
        return v


# ── Notifications ──

class NotificationResponse(BaseModel):
    id: str
    userId: str
    body: str
    link: Optional[str] = None
    seen: bool = False
    createdTime: datetime


# ── Server Info ──

class ServerInfoResponse(BaseModel):
    version: str
    network: str
    walletConnected: bool
    syncedHeight: Optional[int] = None
    supportedPaymentMethods: List[str] = ["BEAM"]
