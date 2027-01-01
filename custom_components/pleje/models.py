"""Typed data models for the Pleje API v1.

Field names are those of the API, so ``to_dict`` returns what Pleje sent.
"""

from dataclasses import asdict, dataclass, field
from typing import Any


def _str(value: Any) -> str | None:
    """Return a non-empty string or None."""
    return str(value) if value is not None and value != "" else None


def _int(value: Any) -> int | None:
    """Return an integer or None."""
    return int(value) if value is not None else None


def _number(value: Any) -> float | None:
    """Return a number or None, keeping whole numbers whole."""
    if value is None:
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


@dataclass(frozen=True, slots=True)
class PlejeModel:
    """Base for everything that ends up in an action response."""

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dict."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PlejeFeatures(PlejeModel):
    """What is set up on the server, from GET /api/v1/info."""

    home_assistant: bool
    styr: bool
    web_push: bool
    metriken: bool
    oidc: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeFeatures:
        """Parse feature flags from API payload."""
        return cls(
            home_assistant=bool(data.get("home_assistant", False)),
            styr=bool(data.get("styr", False)),
            web_push=bool(data.get("web_push", False)),
            metriken=bool(data.get("metriken", False)),
            oidc=bool(data.get("oidc", False)),
        )


@dataclass(frozen=True, slots=True)
class PlejeInfo:
    """Instance metadata from GET /api/v1/info."""

    version: str
    instanz_id: str
    haushalt_name: str | None
    link: str | None
    # What the API key may do, unknown to servers that do not tell
    bereich: str | None
    funktionen: PlejeFeatures

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeInfo:
        """Parse instance info from API payload."""
        return cls(
            version=str(data["version"]),
            instanz_id=str(data["instanz_id"]),
            haushalt_name=_str(data.get("haushalt_name")),
            link=_str(data.get("link")),
            bereich=_str(data.get("bereich")),
            funktionen=PlejeFeatures.from_dict(data.get("funktionen") or {}),
        )


@dataclass(frozen=True, slots=True)
class PlejeTaskDevice(PlejeModel):
    """The thing in the house a task belongs to."""

    id: int
    name: str
    art: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTaskDevice:
        """Parse the device of a task."""
        return cls(id=int(data["id"]), name=str(data["name"]), art=_str(data.get("art")))


@dataclass(frozen=True, slots=True)
class PlejeTaskMaterial(PlejeModel):
    """Material a task consumes."""

    id: int
    name: str
    menge: float
    bestand: float | None
    unterwegs: float
    fehlt: float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTaskMaterial:
        """Parse the material of a task."""
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            menge=_number(data.get("menge")) or 0,
            bestand=_number(data.get("bestand")),
            unterwegs=_number(data.get("unterwegs")) or 0,
            fehlt=_number(data.get("fehlt")) or 0,
        )


@dataclass(frozen=True, slots=True)
class PlejeTaskGuide(PlejeModel):
    """Instructions attached to a task."""

    schritte: list[str]
    teilenummer: str | None
    url: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTaskGuide:
        """Parse the instructions of a task."""
        return cls(
            schritte=[str(step) for step in data.get("schritte") or []],
            teilenummer=_str(data.get("teilenummer")),
            url=_str(data.get("url")),
        )


@dataclass(frozen=True, slots=True)
class PlejeTask(PlejeModel):
    """A maintenance task."""

    id: int
    titel: str
    art: str | None
    wichtig: bool
    geraet: PlejeTaskDevice | None
    raum: str | None
    stand: str
    faellig_am: str | None
    tage: int | None
    text: str | None
    rhythmus: str | None
    letzte: str | None
    verschoben: bool
    notiz: str | None
    material: PlejeTaskMaterial | None
    anleitung: PlejeTaskGuide | None
    auslassbar: bool
    pfad: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTask:
        """Parse a task from API payload."""
        device = data.get("geraet")
        material = data.get("material")
        guide = data.get("anleitung")
        return cls(
            id=int(data["id"]),
            titel=str(data["titel"]),
            art=_str(data.get("art")),
            wichtig=bool(data.get("wichtig", False)),
            geraet=PlejeTaskDevice.from_dict(device) if device else None,
            raum=_str(data.get("raum")),
            stand=str(data["stand"]),
            faellig_am=_str(data.get("faellig_am")),
            tage=_int(data.get("tage")),
            text=_str(data.get("text")),
            rhythmus=_str(data.get("rhythmus")),
            letzte=_str(data.get("letzte")),
            verschoben=bool(data.get("verschoben", False)),
            notiz=_str(data.get("notiz")),
            material=PlejeTaskMaterial.from_dict(material) if material else None,
            anleitung=PlejeTaskGuide.from_dict(guide) if guide else None,
            auslassbar=bool(data.get("auslassbar", False)),
            pfad=_str(data.get("pfad")),
        )

    @property
    def due_date(self) -> str | None:
        """Ignore the original date of a purchase covered by stock or an order."""
        if self.art == "vorlauf" and self.material is not None and not self.material.fehlt:
            return None
        return self.faellig_am

    @property
    def geraet_name(self) -> str | None:
        """Return the name of the device, if the task has one."""
        return self.geraet.name if self.geraet is not None else None


@dataclass(frozen=True, slots=True)
class PlejeTaskList(PlejeModel):
    """Response from GET /api/v1/aufgaben, most urgent first."""

    heute: str
    aufgaben: list[PlejeTask]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTaskList:
        """Parse the task list."""
        return cls(
            heute=str(data["heute"]),
            aufgaben=[PlejeTask.from_dict(task) for task in data["aufgaben"]],
        )


@dataclass(frozen=True, slots=True)
class PlejeTaskCounts:
    """Number of tasks per state."""

    ueberfaellig: int
    woche: int
    bald: int
    spaeter: int
    unbekannt: int
    jetzt: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeTaskCounts:
        """Parse the task counters."""
        return cls(
            ueberfaellig=int(data["ueberfaellig"]),
            woche=int(data["woche"]),
            bald=int(data["bald"]),
            spaeter=int(data["spaeter"]),
            unbekannt=int(data.get("unbekannt", 0)),
            jetzt=int(data["jetzt"]),
        )


@dataclass(frozen=True, slots=True)
class PlejeBatteryCounts(PlejeModel):
    """Number of batteries that need attention."""

    alle: int
    leer: int
    bald: int
    still: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeBatteryCounts:
        """Parse the battery counters."""
        return cls(
            alle=int(data["alle"]),
            leer=int(data["leer"]),
            bald=int(data["bald"]),
            still=int(data["still"]),
        )


@dataclass(frozen=True, slots=True)
class PlejeToday:
    """Overview from GET /api/v1/heute."""

    heute: str
    zahlen: PlejeTaskCounts
    wichtig_ueberfaellig: int
    naechste: PlejeTask | None
    batterien_bekannt: bool
    batterien: PlejeBatteryCounts
    material_bestellen: int
    material_unterwegs: int
    ha_verbunden: bool | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeToday:
        """Parse the overview."""
        next_task = data.get("naechste")
        return cls(
            heute=str(data["heute"]),
            zahlen=PlejeTaskCounts.from_dict(data["zahlen"]),
            wichtig_ueberfaellig=int(data["wichtig_ueberfaellig"]),
            naechste=PlejeTask.from_dict(next_task) if next_task else None,
            batterien_bekannt=bool(data["batterien"]["bekannt"]),
            batterien=PlejeBatteryCounts.from_dict(data["batterien"]),
            ha_verbunden=connected
            if isinstance(connected := data.get("ha_verbunden"), bool)
            else None,
            material_bestellen=int(data["material"]["bestellen"]),
            material_unterwegs=int(data["material"].get("unterwegs", 0)),
        )


@dataclass(frozen=True, slots=True)
class PlejeCompletion:
    """Entry of GET /api/v1/erledigt."""

    id: int
    art: str
    aufgabe_id: int | None
    am: str
    titel: str
    geraet: str | None
    notiz: str | None
    quelle: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeCompletion:
        """Parse a completed task or battery change."""
        return cls(
            id=int(data["id"]),
            art=str(data["art"]),
            aufgabe_id=_int(data.get("aufgabe_id")),
            am=str(data["am"]),
            titel=str(data["titel"]),
            geraet=_str(data.get("geraet")),
            notiz=_str(data.get("notiz")),
            quelle=_str(data.get("quelle")),
        )


@dataclass(frozen=True, slots=True)
class PlejeCalendarEntry:
    """Entry of GET /api/v1/kalender."""

    id: str
    datum: str
    titel: str
    geraet: str | None
    raum: str | None
    art: str
    beschreibung: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeCalendarEntry:
        """Parse a calendar entry."""
        return cls(
            id=str(data["id"]),
            datum=str(data["datum"]),
            titel=str(data["titel"]),
            geraet=_str(data.get("geraet")),
            raum=_str(data.get("raum")),
            art=str(data["art"]),
            beschreibung=_str(data.get("beschreibung")),
        )


@dataclass(frozen=True, slots=True)
class PlejeNextDue(PlejeModel):
    """When a task is due again after completing it."""

    stand: str
    faellig_am: str | None
    tage: int | None
    text: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeNextDue:
        """Parse the next due date."""
        return cls(
            stand=str(data["stand"]),
            faellig_am=_str(data.get("faellig_am")),
            tage=_int(data.get("tage")),
            text=_str(data.get("text")),
        )


@dataclass(frozen=True, slots=True)
class PlejeCompleteResult(PlejeModel):
    """Response from POST /api/v1/aufgaben/{id}/erledigen."""

    erledigt_id: int
    titel: str
    am: str
    naechste: PlejeNextDue | None
    material: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeCompleteResult:
        """Parse the result of completing a task."""
        next_due = data.get("naechste")
        return cls(
            erledigt_id=int(data["erledigt_id"]),
            titel=str(data["titel"]),
            am=str(data["am"]),
            naechste=PlejeNextDue.from_dict(next_due) if next_due else None,
            material=_str(data.get("material")),
        )


@dataclass(frozen=True, slots=True)
class PlejeSkipResult(PlejeModel):
    """Response from POST /api/v1/aufgaben/{id}/auslassen."""

    erledigt_id: int
    aufgabe: PlejeTask

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeSkipResult:
        """Parse the result of skipping a task."""
        return cls(
            erledigt_id=int(data["erledigt_id"]),
            aufgabe=PlejeTask.from_dict(data["aufgabe"]),
        )


@dataclass(frozen=True, slots=True)
class PlejeBattery(PlejeModel):
    """Battery-powered device from GET /api/v1/batterien."""

    id: str
    name: str
    stand: float | None
    # "leer" or "gut" from devices that do not report a level. Since Pleje 0.5.0
    meldet: str | None
    zelltyp: str | None
    anzahl: int | None
    gewechselt_am: str | None
    leer: bool
    bald: bool
    still: bool
    still_seit_tagen: int | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeBattery:
        """Parse a battery."""
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            stand=_number(data.get("stand")),
            meldet=_str(data.get("meldet")),
            zelltyp=_str(data.get("zelltyp")),
            anzahl=_int(data.get("anzahl")),
            gewechselt_am=_str(data.get("gewechselt_am")),
            leer=bool(data.get("leer", False)),
            bald=bool(data.get("bald", False)),
            still=bool(data.get("still", False)),
            still_seit_tagen=_int(data.get("still_seit_tagen")),
        )


@dataclass(frozen=True, slots=True)
class PlejeBatteryNeed(PlejeModel):
    """Cells to buy, from GET /api/v1/batterien."""

    typ: str
    menge: int
    vorrat: float | None
    fehlt: float
    auf_der_liste: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeBatteryNeed:
        """Parse a line of the shopping note."""
        return cls(
            typ=str(data["typ"]),
            menge=int(data["menge"]),
            vorrat=_number(data.get("vorrat")),
            fehlt=_number(data.get("fehlt")) or 0,
            auf_der_liste=bool(data.get("auf_der_liste", False)),
        )


@dataclass(frozen=True, slots=True)
class PlejeBatteries(PlejeModel):
    """Response from GET /api/v1/batterien."""

    bekannt: bool
    styr: bool
    zahlen: PlejeBatteryCounts
    batterien: list[PlejeBattery]
    zettel: list[PlejeBatteryNeed]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeBatteries:
        """Parse the battery overview."""
        return cls(
            bekannt=bool(data["bekannt"]),
            styr=bool(data.get("styr", False)),
            zahlen=PlejeBatteryCounts.from_dict(data["zahlen"]),
            batterien=[PlejeBattery.from_dict(item) for item in data["batterien"]],
            zettel=[PlejeBatteryNeed.from_dict(item) for item in data.get("zettel") or []],
        )


@dataclass(frozen=True, slots=True)
class PlejeBatteryReplacedResult(PlejeModel):
    """Response from POST /api/v1/batterien/gewechselt."""

    wechsel_id: int
    name: str
    hinweise: list[str]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeBatteryReplacedResult:
        """Parse the result of a battery change."""
        return cls(
            wechsel_id=int(data["wechsel_id"]),
            name=str(data["name"]),
            hinweise=[str(hint) for hint in data.get("hinweise") or []],
        )


@dataclass(frozen=True, slots=True)
class PlejeOrder(PlejeModel):
    """Material that has been ordered but has not arrived."""

    id: int
    menge: float
    bestellt_am: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeOrder:
        """Parse an open order."""
        return cls(
            id=int(data["id"]),
            menge=_number(data["menge"]) or 0,
            bestellt_am=_str(data.get("bestellt_am")),
        )


@dataclass(frozen=True, slots=True)
class PlejeMaterialUse(PlejeModel):
    """Task that consumes a material."""

    titel: str
    geraet: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeMaterialUse:
        """Parse the use of a material."""
        return cls(titel=str(data["titel"]), geraet=_str(data.get("geraet")))


@dataclass(frozen=True, slots=True)
class PlejeMaterialDevice(PlejeModel):
    """The thing in the house a material is for."""

    id: int
    name: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeMaterialDevice:
        """Parse the device of a material."""
        return cls(id=int(data["id"]), name=str(data["name"]))


@dataclass(frozen=True, slots=True)
class PlejeMaterial(PlejeModel):
    """Consumable from GET /api/v1/material.

    Before 0.2.1, Pleje did not say which device a material is for, what its
    stock counts, and when it asks for more.
    """

    id: int
    name: str
    bestand: float | None
    einheit: str | None
    geraet: PlejeMaterialDevice | None
    erinnern_ab: float | None
    fehlt: float
    teilenummer: str | None
    url: str | None
    fehlt_insgesamt: float | None = None
    unterwegs: list[PlejeOrder] = field(default_factory=list)
    aufgaben: list[PlejeMaterialUse] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Preserve the older action response when Pleje omits the total shortage."""
        result = asdict(self)
        if self.fehlt_insgesamt is None:
            del result["fehlt_insgesamt"]
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeMaterial:
        """Parse a material."""
        device = data.get("geraet")
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            bestand=_number(data.get("bestand")),
            einheit=_str(data.get("einheit")),
            geraet=PlejeMaterialDevice.from_dict(device) if device else None,
            erinnern_ab=_number(data.get("erinnern_ab")),
            fehlt=_number(data.get("fehlt")) or 0,
            teilenummer=_str(data.get("teilenummer")),
            url=_str(data.get("url")),
            fehlt_insgesamt=_number(data.get("fehlt_insgesamt")),
            unterwegs=[PlejeOrder.from_dict(item) for item in data.get("unterwegs") or []],
            aufgaben=[PlejeMaterialUse.from_dict(item) for item in data.get("aufgaben") or []],
        )


@dataclass(frozen=True, slots=True)
class PlejeStockResult(PlejeModel):
    """Response from PATCH /api/v1/material/{id}."""

    id: int
    name: str
    bestand: float | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeStockResult:
        """Parse the new stock of a material."""
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            bestand=_number(data.get("bestand")),
        )


@dataclass(frozen=True, slots=True)
class PlejeConnectResult:
    """Response from POST /api/v1/verbund."""

    # Whether the other app knows Pleje now as well
    gegenseitig: bool
    # Why it does not, unknown to servers that do not tell
    grund: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlejeConnectResult:
        """Parse what became of a new connection."""
        reason = data.get("grund")
        return cls(
            gegenseitig=data.get("gegenseitig") is True,
            grund=reason.strip() or None if isinstance(reason, str) else None,
        )


@dataclass(frozen=True, slots=True)
class PlejeSseEvent:
    """Single Server-Sent Event from GET /api/v1/ereignisse."""

    event_type: str
    data: dict[str, Any]
