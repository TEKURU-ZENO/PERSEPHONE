"""
backend/python/compute/evidence_rag/sources.py

Clients for CIViC, FDA drug labels, PubMed and ClinicalTrials.gov. Requests carry only gene, drug and
disease terms, never a patient's identity. Responses are cached on disk so a run can be repeated.
A source that cannot be reached raises SourceError, so "no evidence" and "could not look" stay different.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.python.compute.evidence_rag.schemas import ADVERSE, AGAINST, NEUTRAL, NO_BENEFIT, RESISTANCE, SUPPORTS, TRIAL_OPTION, Passage

ROOT_DIR = Path(__file__).resolve().parents[4]
CACHE_DIR = ROOT_DIR / "datasets" / "evidence_cache"
CACHE_DAYS = float(os.getenv("PERSEPHONE_EVIDENCE_CACHE_DAYS", "30"))
TIMEOUT_SECONDS = 25
USER_AGENT = "PERSEPHONE-research/1.0"
TOOL_NAME = "persephone"
NCBI_MIN_INTERVAL_SECONDS = 0.11 if os.getenv("NCBI_API_KEY") else 0.36
MAX_LABEL_CHARS = 8000

CIVIC_URL = "https://civicdb.org/api/graphql"
FDA_URL = "https://api.fda.gov/drug/label.json"
# openFDA lacks some current labels (osimertinib, pembrolizumab and selpercatinib among them in November 2026),
# so DailyMed, which publishes every current label, is asked when openFDA has none.
DAILYMED_URL = "https://dailymed.nlm.nih.gov/dailymed/services/v2"
# LOINC section code for Drug Interactions in a structured product label.
DRUG_INTERACTIONS_LOINC = "34073-7"
INDICATIONS_LOINC = "34067-9"
HL7 = "{urn:hl7-org:v3}"
EUTILS_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
TRIALS_URL = "https://clinicaltrials.gov/api/v2/studies"
MOALMANAC_URL = "https://moalmanac.org/api/assertions"
MOALMANAC_TIERS = {"FDA-Approved": 1, "Guideline": 1, "Clinical evidence": 2, "Clinical trial": 2, "Inferential": 3, "Preclinical": 3}

CIVIC_QUERY = """query($term: String!) {
  evidenceItems(molecularProfileName: $term, status: ACCEPTED, evidenceType: PREDICTIVE, first: 100) {
    nodes {
      id name description evidenceDirection evidenceLevel significance
      therapies { name }
      disease { name }
      molecularProfile { name }
      source { citationId sourceType title publicationYear }
    }
  }
}"""

# Broad results are kept only for these profile kinds, so a gene search does not bring in "BRCA1 Expression".
GENE_LEVEL_PROFILES = ("mutation", "loss-of-function", "loss", "oncogenic mutation", "amplification", "overexpression", "fusion", "rearrangement")
CIVIC_TIERS = {"A": 1, "B": 1, "C": 2, "D": 3, "E": 3}
TOP_PUBLICATION_TYPES = ("Randomized Controlled Trial", "Meta-Analysis", "Practice Guideline", "Systematic Review", "Clinical Trial, Phase III")
TRIAL_PUBLICATION_WORD = "Clinical Trial"


class SourceError(RuntimeError):
    """A source could not be reached or returned something unreadable."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _clean(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("�", " ")).strip()


class EvidenceSources:
    """Live sources. Tests replace this with an object offering the same four methods."""

    _ncbi_lock = threading.Lock()
    _ncbi_last = 0.0

    def __init__(self, cache_dir: Optional[Path] = CACHE_DIR, cache_days: float = CACHE_DAYS):
        self.cache_dir = cache_dir
        self.cache_days = cache_days

    def _cache_path(self, key: str) -> Optional[Path]:
        if not self.cache_dir:
            return None
        return Path(self.cache_dir) / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.json"

    def _cached(self, key: str) -> Optional[str]:
        path = self._cache_path(key)
        if path and path.exists() and time.time() - path.stat().st_mtime < self.cache_days * 86400:
            return json.loads(path.read_text(encoding="utf-8"))["body"]
        return None

    def _store(self, key: str, body: str) -> None:
        path = self._cache_path(key)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"request": key, "retrieved_at": _now(), "body": body}), encoding="utf-8")

    def _fetch(self, url: str, data: Optional[bytes] = None, not_found_ok: bool = False, polite_ncbi: bool = False) -> str:
        key = url + (data.decode("utf-8") if data else "")
        cached = self._cached(key)
        if cached is not None:
            return cached

        headers = {"User-Agent": USER_AGENT}
        if data:
            headers["Content-Type"] = "application/json"
        error: Optional[Exception] = None
        for attempt in range(3):
            if polite_ncbi:
                self._wait_for_ncbi()
            try:
                request = urllib.request.Request(url, data=data, headers=headers)
                with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                    body = response.read().decode("utf-8", errors="replace")
                self._store(key, body)
                return body
            except urllib.error.HTTPError as err:
                if err.code == 404 and not_found_ok:
                    self._store(key, "")
                    return ""
                error = err
                if err.code not in (429, 500, 502, 503, 504):
                    break
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as err:
                error = err
            time.sleep(1.0 + attempt)
        raise SourceError(f"{urllib.parse.urlsplit(url).netloc}: {type(error).__name__}: {error}")

    @classmethod
    def _wait_for_ncbi(cls) -> None:
        with cls._ncbi_lock:
            pause = NCBI_MIN_INTERVAL_SECONDS - (time.monotonic() - cls._ncbi_last)
            if pause > 0:
                time.sleep(pause)
            cls._ncbi_last = time.monotonic()

    def civic(self, term: str, gene_level: bool = False) -> List[Passage]:
        """Predictive evidence items for a molecular profile. Profiles that also need a second alteration are left out."""
        body = self._fetch(CIVIC_URL, json.dumps({"query": CIVIC_QUERY, "variables": {"term": term}}).encode("utf-8"))
        try:
            payload = json.loads(body)
            nodes = payload["data"]["evidenceItems"]["nodes"]
        except (ValueError, KeyError, TypeError) as err:
            raise SourceError(f"civicdb.org: unreadable response ({err})")
        return [p for p in (parse_civic_item(n, term, gene_level) for n in nodes) if p]

    def civic_with_fusion(self, term: str) -> List[Passage]:
        """
        Evidence items whose profile is this alteration together with a fusion, such as "BCR::ABL1 Fusion AND ABL1
        T315I". CIViC records kinase resistance mutations this way, because the fusion defines the disease. Only the
        resistance check reads these, since a patient may not have the fusion.
        """
        body = self._fetch(CIVIC_URL, json.dumps({"query": CIVIC_QUERY, "variables": {"term": term}}).encode("utf-8"))
        try:
            nodes = json.loads(body)["data"]["evidenceItems"]["nodes"]
        except (ValueError, KeyError, TypeError) as err:
            raise SourceError(f"civicdb.org: unreadable response ({err})")
        return [p for p in (parse_civic_item(n, term, False, with_fusion=True) for n in nodes) if p]

    _moalmanac_lock = threading.Lock()
    _moalmanac_parsed: Dict[str, Any] = {}

    def _moalmanac_assertions(self) -> List[Dict[str, Any]]:
        """The whole MOAlmanac list is one 2 MB file, so it is fetched and parsed once per process and cache folder."""
        key = str(self.cache_dir)
        with self._moalmanac_lock:
            if key not in self._moalmanac_parsed:
                body = self._fetch(MOALMANAC_URL)
                try:
                    self._moalmanac_parsed[key] = json.loads(body)
                except ValueError as err:
                    raise SourceError(f"moalmanac.org: unreadable response ({err})")
            return self._moalmanac_parsed[key]

    def moalmanac(self, gene: str, alteration: Optional[str]) -> List[Passage]:
        """MOAlmanac assertions about this alteration, or about the gene in general."""
        assertions = self._moalmanac_assertions()
        found = []
        for assertion in assertions:
            record = read_moalmanac_assertion(assertion)
            if record and moalmanac_matches(record, gene, alteration):
                found.append(moalmanac_passage(record, assertion))
        return found

    def fda_label(self, drug: str) -> Optional[Passage]:
        """The drug's own label. A label for a different product that only mentions the drug is not used."""
        for field in ("openfda.generic_name", "openfda.substance_name"):
            query = urllib.parse.urlencode({"search": f'{field}:"{drug}"', "limit": 10})
            body = self._fetch(f"{FDA_URL}?{query}", not_found_ok=True)
            if not body:
                continue
            try:
                results = json.loads(body).get("results", [])
            except ValueError as err:
                raise SourceError(f"api.fda.gov: unreadable response ({err})")
            passage = parse_fda_label(results, drug)
            if passage:
                return passage
        return self._dailymed_label(drug)

    def fda_interactions(self, drug: str) -> Optional[str]:
        """The Drug Interactions section of the drug's own openFDA label, or None if there is none.
        The request is the same one fda_label makes, so it is usually read from the cache."""
        for field in ("openfda.generic_name", "openfda.substance_name"):
            query = urllib.parse.urlencode({"search": f'{field}:"{drug}"', "limit": 10})
            body = self._fetch(f"{FDA_URL}?{query}", not_found_ok=True)
            if not body:
                continue
            try:
                results = json.loads(body).get("results", [])
            except ValueError as err:
                raise SourceError(f"api.fda.gov: unreadable response ({err})")
            text = parse_fda_interactions(results, drug)
            if text:
                return text
        # openFDA lacks some current labels (osimertinib among them); DailyMed has the same SPL documents.
        found = self._dailymed_section(drug, DRUG_INTERACTIONS_LOINC)
        return found[1] if found else None

    def _dailymed_label(self, drug: str) -> Optional[Passage]:
        """The newest DailyMed label whose only active ingredient is this drug, as an FDA label passage."""
        found = self._dailymed_section(drug, INDICATIONS_LOINC)
        if not found:
            return None
        spl, text = found
        brand = re.sub(r"\s*\(.*", "", spl.get("title", "")).strip() or drug
        return Passage(
            evidence_id=f"FDA:{spl['setid']}", source="fda_label", title=f"FDA label: {brand} ({drug})",
            text=text[:MAX_LABEL_CHARS], url=f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={spl['setid']}",
            year=(spl.get("published_date") or "")[-4:] or None, tier=1, stance=NEUTRAL, therapies=[drug], retrieved_at=_now(),
        )

    def _dailymed_section(self, drug: str, loinc: str) -> Optional[Tuple[Dict[str, Any], str]]:
        """(listing entry, section text) for one section of the newest DailyMed label whose only active ingredient is this drug."""
        body = self._fetch(f"{DAILYMED_URL}/spls.json?" + urllib.parse.urlencode({"drug_name": drug, "pagesize": 50}), not_found_ok=True)
        if not body:
            return None
        try:
            listing = json.loads(body).get("data", [])
        except ValueError as err:
            raise SourceError(f"dailymed.nlm.nih.gov: unreadable response ({err})")
        single = [s for s in listing if re.search(rf"\(\s*{re.escape(drug)}\s*\)", s.get("title", ""), re.IGNORECASE)]
        for spl in sorted(single, key=lambda s: s.get("published_date", ""), reverse=True)[:3]:
            xml = self._fetch(f"{DAILYMED_URL}/spls/{spl['setid']}.xml", not_found_ok=True)
            if not xml:
                continue
            try:
                root = ET.fromstring(xml)
            except ET.ParseError as err:
                raise SourceError(f"dailymed.nlm.nih.gov: unreadable label ({err})")
            for section in root.iter(f"{HL7}section"):
                code = section.find(f"{HL7}code")
                if code is not None and code.get("code") == loinc:
                    text = _clean(" ".join(section.itertext()))
                    if text:
                        return spl, text
        return None

    def pubmed(self, query: str, retmax: int = 12) -> List[Passage]:
        params: Dict[str, Any] = {"db": "pubmed", "term": query, "retmax": retmax, "retmode": "json", "sort": "relevance", "tool": TOOL_NAME}
        if os.getenv("NCBI_API_KEY"):
            params["api_key"] = os.environ["NCBI_API_KEY"]
        body = self._fetch(f"{EUTILS_URL}/esearch.fcgi?{urllib.parse.urlencode(params)}", polite_ncbi=True)
        try:
            ids = json.loads(body)["esearchresult"]["idlist"]
        except (ValueError, KeyError) as err:
            raise SourceError(f"PubMed search: unreadable response ({err})")
        if not ids:
            return []
        params = {"db": "pubmed", "id": ",".join(ids), "retmode": "xml", "tool": TOOL_NAME}
        if os.getenv("NCBI_API_KEY"):
            params["api_key"] = os.environ["NCBI_API_KEY"]
        xml_body = self._fetch(f"{EUTILS_URL}/efetch.fcgi?{urllib.parse.urlencode(params)}", polite_ncbi=True)
        return parse_pubmed_xml(xml_body)

    def trials(self, condition: str, term: str, page_size: int = 5) -> List[Passage]:
        params = {
            "query.cond": condition,
            "query.term": term,
            "filter.overallStatus": "RECRUITING",
            "pageSize": page_size,
            "fields": "NCTId,BriefTitle,OverallStatus,Phase,BriefSummary,EligibilityCriteria,InterventionName,Condition",
        }
        body = self._fetch(f"{TRIALS_URL}?{urllib.parse.urlencode(params)}")
        try:
            studies = json.loads(body).get("studies", [])
        except ValueError as err:
            raise SourceError(f"clinicaltrials.gov: unreadable response ({err})")
        return [p for p in (parse_trial(s) for s in studies) if p]


class WithoutSources:
    """Sources with some turned off, as when a benchmark's answer key comes from one of them."""

    def __init__(self, inner: EvidenceSources, excluded: Sequence[str]):
        self.inner = inner
        self.excluded = set(excluded)

    def civic(self, term: str, gene_level: bool = False) -> List[Passage]:
        return [] if "civic" in self.excluded else self.inner.civic(term, gene_level)

    def civic_with_fusion(self, term: str) -> List[Passage]:
        return [] if "civic" in self.excluded else self.inner.civic_with_fusion(term)

    def moalmanac(self, gene: str, alteration: Optional[str]) -> List[Passage]:
        return [] if "moalmanac" in self.excluded else self.inner.moalmanac(gene, alteration)

    def fda_label(self, drug: str) -> Optional[Passage]:
        return None if "fda_label" in self.excluded else self.inner.fda_label(drug)

    def fda_interactions(self, drug: str) -> Optional[str]:
        return None if "fda_label" in self.excluded else self.inner.fda_interactions(drug)

    def pubmed(self, query: str, retmax: int = 12) -> List[Passage]:
        return [] if "pubmed" in self.excluded else self.inner.pubmed(query, retmax)

    def trials(self, condition: str, term: str, page_size: int = 5) -> List[Passage]:
        return [] if "clinicaltrials" in self.excluded else self.inner.trials(condition, term, page_size)


def read_moalmanac_assertion(assertion: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    One assertion as gene, alteration, therapy and stance. Assertions that need several features at once, and
    kinds with no single gene such as tumor mutational burden, are left out.
    """
    features = assertion.get("features") or []
    if assertion.get("deprecated") or len(features) != 1 or len(features[0].get("attributes") or []) != 1:
        return None
    attribute = features[0]["attributes"][0]
    kind = features[0].get("feature_type")
    genes: List[str] = []
    alteration: Optional[str] = None
    if kind in ("somatic_variant", "germline_variant"):
        genes = [attribute.get("gene")]
        change = attribute.get("protein_change")
        alteration = re.sub(r"^p\.", "", change) if change else None
    elif kind == "copy_number":
        genes = [attribute.get("gene")]
        alteration = attribute.get("direction")
    elif kind == "rearrangement":
        genes = [attribute.get("gene1"), attribute.get("gene2")]
        alteration = "Fusion"
    elif kind == "microsatellite_stability" and "high" in str(attribute.get("status") or attribute.get("record_type") or "").lower():
        genes = ["MSI"]
    genes = [g for g in genes if g]

    # A sensitivity of 0 records that the therapy did not work better with this alteration. That is no benefit,
    # which is not the same as resistance.
    against_kind = None
    if assertion.get("therapy_resistance") == 1:
        stance, against_kind = AGAINST, RESISTANCE
    elif assertion.get("therapy_sensitivity") == 0:
        stance, against_kind = AGAINST, NO_BENEFIT
    elif assertion.get("therapy_sensitivity") == 1:
        stance = SUPPORTS
    else:
        return None
    therapy = _clean(assertion.get("therapy_name"))
    if not genes or not therapy:
        return None
    return {
        "id": assertion.get("assertion_id"),
        "genes": genes,
        "alteration": alteration,
        "kind": kind,
        "therapy": therapy,
        "disease": assertion.get("disease") or assertion.get("oncotree_term") or "",
        "stance": stance,
        "against_kind": against_kind,
        "level": assertion.get("predictive_implication"),
    }


def moalmanac_matches(record: Dict[str, Any], gene: str, alteration: Optional[str]) -> bool:
    """A named alteration must match exactly. An assertion about the gene in general applies to any alteration in it."""
    if gene not in record["genes"]:
        return False
    if record["alteration"] is None:
        return True
    return bool(alteration) and record["alteration"].lower() == alteration.lower()


def moalmanac_passage(record: Dict[str, Any], assertion: Dict[str, Any]) -> Passage:
    sources = assertion.get("sources") or []
    pmid = next((str(s["pmid"]) for s in sources if s.get("pmid")), None)
    name = f"{'/'.join(record['genes'])} {record['alteration'] or 'alteration'}"
    return Passage(
        evidence_id=f"MOA:{record['id']}",
        source="moalmanac",
        title=f"MOAlmanac: {name} in {record['disease']}, {record['therapy']}",
        text=f"{name} in {record['disease']}. Therapy: {record['therapy']}. Evidence level: {record['level']}. {_clean(assertion.get('description'))}",
        url="https://moalmanac.org",
        pmid=pmid,
        tier=MOALMANAC_TIERS.get(record["level"], 3),
        stance=record["stance"],
        against_kind=record.get("against_kind"),
        disease=record["disease"],
        therapies=[record["therapy"]],
        retrieved_at=_now(),
    )


def _profile_matches(profile_name: str, term: str, gene_level: bool, with_fusion: bool = False) -> bool:
    """'X AND Y' needs a second alteration the patient may not have. 'X OR Y' is fine if one side is the term."""
    if " AND " in profile_name:
        if not with_fusion or gene_level:
            return False
        parts = [p.strip() for p in profile_name.split(" AND ")]
        others = [p for p in parts if p.lower() != term.lower()]
        return len(others) == len(parts) - 1 and all(p.lower().endswith(" fusion") for p in others)
    for part in profile_name.split(" OR "):
        part = part.strip().lower()
        if gene_level:
            gene, _, kind = part.partition(" ")
            if gene == term.lower() and kind in GENE_LEVEL_PROFILES:
                return True
        elif part == term.lower():
            return True
    return False


def _civic_against_kind(direction: Optional[str], significance: Optional[str]) -> Optional[str]:
    if direction == "SUPPORTS" and significance == "RESISTANCE":
        return RESISTANCE
    if direction == "SUPPORTS" and significance == "ADVERSE_RESPONSE":
        return ADVERSE
    if direction == "DOES_NOT_SUPPORT" and significance in ("SENSITIVITYRESPONSE", "REDUCED_SENSITIVITY"):
        return NO_BENEFIT
    return None


def _civic_stance(direction: Optional[str], significance: Optional[str]) -> str:
    sensitive = significance in ("SENSITIVITYRESPONSE", "REDUCED_SENSITIVITY")
    resistant = significance == "RESISTANCE" or significance == "ADVERSE_RESPONSE"
    if direction == "SUPPORTS":
        return SUPPORTS if sensitive else AGAINST if resistant else NEUTRAL
    if direction == "DOES_NOT_SUPPORT":
        return AGAINST if sensitive else NEUTRAL
    return NEUTRAL


def parse_civic_item(node: Dict[str, Any], term: str, gene_level: bool = False, with_fusion: bool = False) -> Optional[Passage]:
    profile = (node.get("molecularProfile") or {}).get("name") or ""
    therapies = [t.get("name") for t in node.get("therapies") or [] if t.get("name")]
    description = _clean(node.get("description"))
    if not therapies or not description or not _profile_matches(profile, term, gene_level, with_fusion):
        return None

    disease = (node.get("disease") or {}).get("name") or "unspecified disease"
    source = node.get("source") or {}
    level = node.get("evidenceLevel")
    direction = node.get("evidenceDirection")
    significance = node.get("significance")
    pmid = source.get("citationId") if source.get("sourceType") == "PUBMED" else None
    return Passage(
        evidence_id=f"CIVIC:{node.get('name') or 'EID' + str(node.get('id'))}",
        source="civic",
        title=_clean(source.get("title")) or profile,
        text=(
            f"{profile} in {disease}. Therapy: {', '.join(therapies)}. "
            f"CIViC evidence level {level}, {direction} {significance}. {description}"
        ),
        url=f"https://civicdb.org/evidence/{node.get('id')}",
        pmid=str(pmid) if pmid else None,
        year=str(source.get("publicationYear")) if source.get("publicationYear") else None,
        tier=CIVIC_TIERS.get(level, 3),
        stance=_civic_stance(direction, significance),
        against_kind=_civic_against_kind(direction, significance),
        disease=disease,
        therapies=therapies,
        retrieved_at=_now(),
    )


def parse_fda_label(results: List[Dict[str, Any]], drug: str) -> Optional[Passage]:
    wanted = drug.upper()
    for result in results:
        openfda = result.get("openfda") or {}
        names = [n.upper() for n in (openfda.get("generic_name") or []) + (openfda.get("substance_name") or [])]
        if not any(name == wanted or name.split(" ")[0] == wanted for name in names):
            continue
        if any(" AND " in name for name in names):
            continue
        indications = result.get("indications_and_usage") or []
        if not indications:
            continue
        brand = ", ".join(openfda.get("brand_name") or []) or drug
        return Passage(
            evidence_id=f"FDA:{result.get('set_id') or result.get('id')}",
            source="fda_label",
            title=f"FDA label: {brand} ({drug})",
            text=_clean(indications[0])[:MAX_LABEL_CHARS],
            url=f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={result.get('set_id')}",
            year=(result.get("effective_time") or "")[:4] or None,
            tier=1,
            # A label's indications do not address a particular alteration unless they say so.
            stance=NEUTRAL,
            therapies=[drug],
            retrieved_at=_now(),
        )
    return None


def parse_fda_interactions(results: List[Dict[str, Any]], drug: str) -> Optional[str]:
    """The Drug Interactions section of this drug's own single-ingredient label, as plain text."""
    wanted = drug.upper()
    for result in results:
        openfda = result.get("openfda") or {}
        names = [n.upper() for n in (openfda.get("generic_name") or []) + (openfda.get("substance_name") or [])]
        if not any(name == wanted or name.split(" ")[0] == wanted for name in names) or any(" AND " in name for name in names):
            continue
        sections = result.get("drug_interactions") or []
        if sections:
            return _clean(" ".join(sections))
    return None


def _element_text(element: Optional[ET.Element]) -> str:
    return _clean("".join(element.itertext())) if element is not None else ""


def parse_pubmed_xml(xml_body: str) -> List[Passage]:
    try:
        root = ET.fromstring(xml_body)
    except ET.ParseError as err:
        raise SourceError(f"PubMed fetch: unreadable response ({err})")

    passages: List[Passage] = []
    for article in root.findall(".//PubmedArticle"):
        pmid = _element_text(article.find(".//MedlineCitation/PMID"))
        title = _element_text(article.find(".//ArticleTitle"))
        parts = []
        for block in article.findall(".//Abstract/AbstractText"):
            label = block.get("Label")
            content = _element_text(block)
            parts.append(f"{label}: {content}" if label else content)
        abstract = " ".join(parts)
        if not pmid or not abstract:
            continue
        kinds = [_element_text(t) for t in article.findall(".//PublicationTypeList/PublicationType")]
        if any(kind in TOP_PUBLICATION_TYPES for kind in kinds):
            tier = 1
        elif any(TRIAL_PUBLICATION_WORD in kind for kind in kinds):
            tier = 2
        else:
            tier = 3
        passages.append(Passage(
            evidence_id=f"PMID:{pmid}",
            source="pubmed",
            title=title,
            text=abstract,
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            pmid=pmid,
            year=_element_text(article.find(".//PubDate/Year")) or None,
            tier=tier,
            stance=NEUTRAL,
            retrieved_at=_now(),
        ))
    return passages


def parse_trial(study: Dict[str, Any]) -> Optional[Passage]:
    protocol = study.get("protocolSection") or {}
    nct_id = (protocol.get("identificationModule") or {}).get("nctId")
    if not nct_id:
        return None
    title = _clean((protocol.get("identificationModule") or {}).get("briefTitle"))
    summary = _clean((protocol.get("descriptionModule") or {}).get("briefSummary"))
    phases = ", ".join((protocol.get("designModule") or {}).get("phases") or []) or "phase not stated"
    conditions = ", ".join((protocol.get("conditionsModule") or {}).get("conditions") or [])
    interventions = [i.get("name") for i in (protocol.get("armsInterventionsModule") or {}).get("interventions") or [] if i.get("name")]
    eligibility = _clean((protocol.get("eligibilityModule") or {}).get("eligibilityCriteria"))[:600]
    return Passage(
        evidence_id=nct_id,
        source="clinicaltrials",
        title=title,
        text=(
            f"Recruiting trial, {phases}. Conditions: {conditions}. Interventions: {', '.join(interventions)}. "
            f"{summary} Eligibility: {eligibility}"
        ),
        url=f"https://clinicaltrials.gov/study/{nct_id}",
        nct_id=nct_id,
        tier=4,
        stance=TRIAL_OPTION,
        disease=conditions or None,
        therapies=interventions,
        retrieved_at=_now(),
    )
