from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from operator import itemgetter
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit

from .log import get_scraper_logger
from .sites._location import (
    WilayahIndex,
    find_candidate_region_codes,
    get_location_index,
    is_any_region_code_under_prefixes,
    normalize_location_text,
    split_location_segments,
    strip_region_qualifiers,
)
from .types import Job

_LOG = get_scraper_logger()

KeywordSitePair = tuple[str, str]
JobPosition = tuple[KeywordSitePair, int]
_KeepPriority = tuple[int, int, int, int, int]

_COMPANY_LEGAL_FORM_WORDS = frozenset(
    {
        "pt",
        "tbk",
        "cv",
        "persero",
        "ltd",
        "limited",
        "inc",
        "corp",
        "corporation",
        "co",
        "llc",
        "gmbh",
        "pte",
        "sdn",
        "bhd",
        "plc",
    }
)
_PLACEHOLDER_COMPANY_KEYS = frozenset(
    {
        "",
        "confidential",
        "company confidential",
        "confidential company",
        "perusahaan rahasia",
        "rahasia",
        "anonymous",
        "undisclosed",
        "private advertiser",
    }
)
_TITLE_NOISE_WORDS = frozenset(
    {"urgent", "urgently", "wfh", "wfo", "hybrid", "remote", "onsite", "indonesia"}
)
_TITLE_WORD_ALIASES = {
    "sr": "senior",
    "snr": "senior",
    "jr": "junior",
    "jnr": "junior",
    "mgr": "manager",
}
_COUNTRY_LOCATION_SEGMENTS = frozenset({"indonesia"})
_TRACKING_QUERY_KEYS = frozenset(
    {
        "ref",
        "refid",
        "trackingid",
        "tk",
        "from",
        "src",
        "source",
        "position",
        "pagenum",
        "searchid",
        "origin",
    }
)
_TRACKING_QUERY_KEY_PREFIX = "utm_"
_FIELDS_LEFT_OUT_OF_COMPLETENESS = frozenset({"site", "matched_keyword"})
_BRACKETED_TEXT = re.compile(r"\(([^)]*)\)|\[([^\]]*)\]")
_TITLE_SEGMENT_SEPARATOR = re.compile(r"\s+[-|–—]\s+")
_NON_WORD_CHARACTERS = re.compile(r"[^\w+#]+|_+")
_URL_HOST_PREFIX = "www."
_REGION_CODE_LEVEL_SEPARATOR = "."
_UNICODE_COMPATIBILITY_FORM: Literal["NFKC"] = "NFKC"


@dataclass(frozen=True)
class ScrapedJob:
    keyword_site_pair: KeywordSitePair
    position: int
    job: Job


@dataclass(frozen=True)
class _JobMatchKeys:
    listing_key: tuple[str, str] | None
    url_key: str | None
    company_title_key: tuple[str, str] | None
    location: str | None


@dataclass(frozen=True)
class _KeptJob:
    scraped_job: ScrapedJob
    match_keys: _JobMatchKeys


@dataclass
class _KeptJobLookup:
    by_listing_key: dict[tuple[str, str], _KeptJob] = field(default_factory=dict)
    by_url_key: dict[str, _KeptJob] = field(default_factory=dict)
    by_company_title_key: dict[tuple[str, str], list[_KeptJob]] = field(default_factory=dict)


def find_duplicate_job_positions(
    scraped_jobs: list[ScrapedJob], site_order: list[str], keyword_order: list[str]
) -> set[JobPosition]:
    if not scraped_jobs:
        return set()
    location_index = get_location_index()
    kept_job_lookup = _KeptJobLookup()
    duplicate_job_positions: set[JobPosition] = set()
    for scraped_job in _sort_by_keep_priority(scraped_jobs, site_order, keyword_order):
        match_keys = _build_job_match_keys(scraped_job.job, location_index)
        matching_kept_job = _find_matching_kept_job(match_keys, kept_job_lookup, location_index)
        if matching_kept_job is None:
            _remember_kept_job(kept_job_lookup, _KeptJob(scraped_job, match_keys))
            continue
        duplicate_job_positions.add((scraped_job.keyword_site_pair, scraped_job.position))
        _log_duplicate_job(scraped_job, matching_kept_job.scraped_job)
    _log_duplicate_summary(len(scraped_jobs), len(duplicate_job_positions))
    return duplicate_job_positions


def build_company_key(company: str | None) -> str | None:
    kept_company_words: list[str] = []
    for company_word in _split_into_words(company or ""):
        if company_word in _COMPANY_LEGAL_FORM_WORDS:
            continue
        kept_company_words.append(company_word)
    company_key = " ".join(kept_company_words)
    if company_key in _PLACEHOLDER_COMPANY_KEYS:
        return None
    return company_key


def build_title_key(title: str | None, location_index: WilayahIndex | None) -> str | None:
    title_words: list[str] = []
    for part_position, title_part in enumerate(_list_title_parts(_fold_text(title or ""))):
        if part_position > 0 and _is_title_extra(title_part, location_index):
            continue
        title_words.extend(_list_meaningful_title_words(title_part))
    if not title_words:
        return None
    return " ".join(title_words)


def is_same_job_location(
    first_location: str | None, second_location: str | None, location_index: WilayahIndex | None
) -> bool:
    first_city = _find_city_segment(first_location)
    second_city = _find_city_segment(second_location)
    if first_city is None or second_city is None:
        return True
    if first_city == second_city:
        return True
    if location_index is None:
        return False
    first_region_codes = _find_most_specific_region_codes(first_location or "", location_index)
    second_region_codes = _find_most_specific_region_codes(second_location or "", location_index)
    if not first_region_codes or not second_region_codes:
        return False
    if is_any_region_code_under_prefixes(first_region_codes, second_region_codes):
        return True
    return is_any_region_code_under_prefixes(second_region_codes, first_region_codes)


def _sort_by_keep_priority(
    scraped_jobs: list[ScrapedJob], site_order: list[str], keyword_order: list[str]
) -> list[ScrapedJob]:
    prioritized_jobs: list[tuple[_KeepPriority, ScrapedJob]] = []
    for scraped_job in scraped_jobs:
        keep_priority = _build_keep_priority(scraped_job, site_order, keyword_order)
        prioritized_jobs.append((keep_priority, scraped_job))
    prioritized_jobs.sort(key=itemgetter(0))
    sorted_jobs: list[ScrapedJob] = []
    for _, scraped_job in prioritized_jobs:
        sorted_jobs.append(scraped_job)
    return sorted_jobs


def _build_keep_priority(
    scraped_job: ScrapedJob, site_order: list[str], keyword_order: list[str]
) -> _KeepPriority:
    keyword, site = scraped_job.keyword_site_pair
    return (
        _rank_missing_city_last(scraped_job.job),
        -_count_filled_fields(scraped_job.job),
        _find_rank(site, site_order),
        _find_rank(keyword, keyword_order),
        scraped_job.position,
    )


def _rank_missing_city_last(job: Job) -> int:
    if _find_city_segment(job.get("location")) is None:
        return 1
    return 0


def _count_filled_fields(job: Job) -> int:
    filled_field_count = 0
    for field_name, field_value in job.items():
        if field_name in _FIELDS_LEFT_OUT_OF_COMPLETENESS:
            continue
        if field_value is None:
            continue
        if isinstance(field_value, str) and not field_value.strip():
            continue
        filled_field_count += 1
    return filled_field_count


def _find_rank(value: str, ordered_values: list[str]) -> int:
    if value in ordered_values:
        return ordered_values.index(value)
    return len(ordered_values)


def _build_job_match_keys(job: Job, location_index: WilayahIndex | None) -> _JobMatchKeys:
    return _JobMatchKeys(
        listing_key=_build_listing_key(job),
        url_key=_build_url_key(job.get("url")),
        company_title_key=_build_company_title_key(job, location_index),
        location=job.get("location"),
    )


def _build_listing_key(job: Job) -> tuple[str, str] | None:
    job_id = job.get("job_id")
    if job_id is None:
        return None
    job_id_text = str(job_id).strip()
    if not job_id_text:
        return None
    return (job["site"], job_id_text)


def _build_url_key(url: str | None) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    url_parts = urlsplit(url.strip())
    host = url_parts.netloc.lower().removeprefix(_URL_HOST_PREFIX)
    if not host:
        return None
    path = url_parts.path.rstrip("/")
    query = _drop_tracking_query_params(url_parts.query)
    if not query:
        return f"{host}{path}"
    return f"{host}{path}?{query}"


def _drop_tracking_query_params(query: str) -> str:
    kept_query_params: list[tuple[str, str]] = []
    for query_key, query_value in parse_qsl(query, keep_blank_values=True):
        lowercase_query_key = query_key.lower()
        if lowercase_query_key.startswith(_TRACKING_QUERY_KEY_PREFIX):
            continue
        if lowercase_query_key in _TRACKING_QUERY_KEYS:
            continue
        kept_query_params.append((query_key, query_value))
    return urlencode(sorted(kept_query_params))


def _build_company_title_key(
    job: Job, location_index: WilayahIndex | None
) -> tuple[str, str] | None:
    company_key = build_company_key(job.get("company"))
    if company_key is None:
        return None
    title_key = build_title_key(job.get("title"), location_index)
    if title_key is None:
        return None
    return (company_key, title_key)


def _find_matching_kept_job(
    match_keys: _JobMatchKeys,
    kept_job_lookup: _KeptJobLookup,
    location_index: WilayahIndex | None,
) -> _KeptJob | None:
    if (
        match_keys.listing_key is not None
        and match_keys.listing_key in kept_job_lookup.by_listing_key
    ):
        return kept_job_lookup.by_listing_key[match_keys.listing_key]
    if match_keys.url_key is not None and match_keys.url_key in kept_job_lookup.by_url_key:
        return kept_job_lookup.by_url_key[match_keys.url_key]
    if match_keys.company_title_key is None:
        return None
    same_company_title_jobs = kept_job_lookup.by_company_title_key.get(
        match_keys.company_title_key, []
    )
    for kept_job in same_company_title_jobs:
        if is_same_job_location(match_keys.location, kept_job.match_keys.location, location_index):
            return kept_job
    return None


def _remember_kept_job(kept_job_lookup: _KeptJobLookup, kept_job: _KeptJob) -> None:
    match_keys = kept_job.match_keys
    if match_keys.listing_key is not None:
        kept_job_lookup.by_listing_key.setdefault(match_keys.listing_key, kept_job)
    if match_keys.url_key is not None:
        kept_job_lookup.by_url_key.setdefault(match_keys.url_key, kept_job)
    if match_keys.company_title_key is not None:
        same_company_title_jobs = kept_job_lookup.by_company_title_key.setdefault(
            match_keys.company_title_key, []
        )
        same_company_title_jobs.append(kept_job)


def _list_title_parts(folded_title: str) -> list[str]:
    bracket_contents: list[str] = []
    for bracket_match in _BRACKETED_TEXT.finditer(folded_title):
        bracket_contents.append(bracket_match.group(1) or bracket_match.group(2) or "")
    title_without_brackets = _BRACKETED_TEXT.sub(" ", folded_title)
    title_segments = _TITLE_SEGMENT_SEPARATOR.split(title_without_brackets)
    return [*title_segments, *bracket_contents]


def _is_title_extra(title_part: str, location_index: WilayahIndex | None) -> bool:
    part_words = _split_into_words(title_part)
    if _are_all_noise_words(part_words):
        return True
    if location_index is None:
        return False
    return len(find_candidate_region_codes(title_part, location_index)) > 0


def _are_all_noise_words(part_words: list[str]) -> bool:
    return _TITLE_NOISE_WORDS.issuperset(part_words)


def _list_meaningful_title_words(title_part: str) -> list[str]:
    meaningful_words: list[str] = []
    for title_word in _split_into_words(title_part):
        full_title_word = _TITLE_WORD_ALIASES.get(title_word, title_word)
        if full_title_word in _TITLE_NOISE_WORDS:
            continue
        meaningful_words.append(full_title_word)
    return meaningful_words


def _find_city_segment(location: str | None) -> str | None:
    normalized_location = normalize_location_text(location or "")
    for location_segment in split_location_segments(normalized_location):
        segment_without_qualifiers = strip_region_qualifiers(location_segment)
        if segment_without_qualifiers in _COUNTRY_LOCATION_SEGMENTS:
            continue
        if segment_without_qualifiers:
            return segment_without_qualifiers
    return None


def _find_most_specific_region_codes(location: str, location_index: WilayahIndex) -> set[str]:
    candidate_region_codes = find_candidate_region_codes(location, location_index)
    most_specific_region_codes: set[str] = set()
    for region_code in candidate_region_codes:
        if _is_parent_of_any_region_code(region_code, candidate_region_codes):
            continue
        most_specific_region_codes.add(region_code)
    return most_specific_region_codes


def _is_parent_of_any_region_code(region_code: str, other_region_codes: set[str]) -> bool:
    child_code_prefix = region_code + _REGION_CODE_LEVEL_SEPARATOR
    for other_region_code in other_region_codes:
        if other_region_code.startswith(child_code_prefix):
            return True
    return False


def _split_into_words(text: str) -> list[str]:
    words: list[str] = []
    for word in _NON_WORD_CHARACTERS.split(_fold_text(text)):
        if word:
            words.append(word)
    return words


def _fold_text(text: str) -> str:
    return unicodedata.normalize(_UNICODE_COMPATIBILITY_FORM, text).lower()


def _log_duplicate_job(dropped_job: ScrapedJob, kept_job: ScrapedJob) -> None:
    dropped_keyword, dropped_site = dropped_job.keyword_site_pair
    kept_keyword, kept_site = kept_job.keyword_site_pair
    _LOG.info(
        "[dedup] drop %s:%s %r at %r (%s), same job as %s:%s %s",
        dropped_site,
        dropped_keyword,
        dropped_job.job.get("title"),
        dropped_job.job.get("company"),
        dropped_job.job.get("url"),
        kept_site,
        kept_keyword,
        kept_job.job.get("url"),
    )


def _log_duplicate_summary(job_count: int, duplicate_count: int) -> None:
    if job_count == 0:
        return
    _LOG.info(
        "[dedup] kept %d/%d job(s), dropped %d duplicate(s)",
        job_count - duplicate_count,
        job_count,
        duplicate_count,
    )
