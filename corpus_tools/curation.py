"""Curation, author influence taxonomy, and corpus gap analysis for GRRM prediction project."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from corpus_tools.db import CorpusDatabase
from corpus_tools.paths import inventory_db_path

# -----------------------------------------------------------------------------
# TARGET AUTHOR INFLUENCE TAXONOMY
# -----------------------------------------------------------------------------

# Tier 1: George R. R. Martin Core Works
GRRM_AUTHOR_KEYS = {
    "george r. r. martin", "george r.r. martin", "george rr martin",
    "george r. martin", "grrm", "george r. r. marting", "martin, george r. r."
}

# Tier 2: Direct Influences & Literary Roots
DIRECT_INFLUENCE_AUTHORS = {
    # Jack Vance: Worldbuilding, cynicism, baroque naming, Dying Earth / Lyonesse
    "jack vance": "Jack Vance (Dying Earth, Lyonesse, Tschai, Demon Princes)",
    "vance, jack": "Jack Vance",
    
    # Michael Moorcock: Elric, anti-hero subversion, dark fantasy tropes
    "michael moorcock": "Michael Moorcock (Elric of Melniboné, Corum, Eternal Champion)",
    "moorcock, michael": "Michael Moorcock",
    
    # Robert E. Howard: Gritty visceral low fantasy, Conan, Kull, Solomon Kane
    "robert e. howard": "Robert E. Howard (Conan, Kull, Solomon Kane, Bran Mak Morn)",
    "howard, robert e.": "Robert E. Howard",
    "robert ervin howard": "Robert E. Howard",
    
    # H.P. Lovecraft: Cosmic dread, ancient entities, Drowned God / Asshai roots
    "h. p. lovecraft": "H. P. Lovecraft (Cthulhu Mythos, Cosmic Horror)",
    "h.p. lovecraft": "H. P. Lovecraft",
    "howard phillips lovecraft": "H. P. Lovecraft",
    "lovecraft, h. p.": "H. P. Lovecraft",
    
    # Tad Williams: Memory, Sorrow and Thorn (The direct modern inspiration for ASOIAF)
    "tad williams": "Tad Williams (Memory, Sorrow, and Thorn / Osten Ard)",
    "williams, tad": "Tad Williams",
    
    # Maurice Druon: The Accursed Kings / Les Rois Maudits (The historical template for Westeros intrigue)
    "maurice druon": "Maurice Druon (The Accursed Kings / Les Rois Maudits)",
    "druon, maurice": "Maurice Druon",
    
    # Roger Zelazny: Chronicles of Amber, Lord of Light (GRRM's close mentor & friend)
    "roger zelazny": "Roger Zelazny (Chronicles of Amber, Lord of Light)",
    "zelazny, roger": "Roger Zelazny",
    
    # Fritz Leiber: Fafhrd and the Gray Mouser, sword & sorcery rogues
    "fritz leiber": "Fritz Leiber (Fafhrd and the Gray Mouser)",
    "leiber, fritz": "Fritz Leiber",
    
    # Mervyn Peake: Gormenghast (Grotesque castle intrigue, complex court characters)
    "mervyn peake": "Mervyn Peake (Gormenghast)",
    "peake, mervyn": "Mervyn Peake",
    
    # Clark Ashton Smith & Lord Dunsany (Pulp fantasy pioneers)
    "clark ashton smith": "Clark Ashton Smith (Zothique, Hyperborea)",
    "lord dunsany": "Lord Dunsany (The King of Elfland's Daughter, Gods of Pegāna)",
    "dunsany, lord": "Lord Dunsany",
    
    # Frank Herbert: Dune (Dynastic feud, political maneuvering, desert prophecies)
    "frank herbert": "Frank Herbert (Dune Chronicles)",
    "herbert, frank": "Frank Herbert",

    # Robert A. Heinlein & Ursula K. Le Guin (Major classic sci-fi influences)
    "robert a. heinlein": "Robert A. Heinlein (Classic Sci-Fi)",
    "heinlein, robert a.": "Robert A. Heinlein",
    "ursula k. le guin": "Ursula K. Le Guin (Earthsea, Hainish Cycle)",
    "le guin, ursula k.": "Ursula K. Le Guin",
}

# Tier 3: Influential Sci-Fi / Fantasy Genre Pillars
SFF_PILLARS_AUTHORS = {
    "j. r. r. tolkien": "J. R. R. Tolkien (Lord of the Rings, Silmarillion)",
    "j.r.r. tolkien": "J. R. R. Tolkien",
    "tolkien, j. r. r.": "J. R. R. Tolkien",
    "gene wolfe": "Gene Wolfe (Book of the New Sun)",
    "wolfe, gene": "Gene Wolfe",
    "dan simmons": "Dan Simmons (Hyperion Cantos)",
    "simmons, dan": "Dan Simmons",
    "joe abercrombie": "Joe Abercrombie (First Law)",
    "abercrombie, joe": "Joe Abercrombie",
    "robin hobb": "Robin Hobb (Realm of the Elderlings)",
    "hobb, robin": "Robin Hobb",
    "brandon sanderson": "Brandon Sanderson (Cosmere)",
    "sanderson, brandon": "Brandon Sanderson",
    "terry pratchett": "Terry Pratchett (Discworld)",
    "pratchett, terry": "Terry Pratchett",
    "neil gaiman": "Neil Gaiman (Sandman, American Gods)",
    "gaiman, neil": "Neil Gaiman",
    "philip k. dick": "Philip K. Dick (Speculative Fiction)",
    "dick, philip k.": "Philip K. Dick",
    "arthur c. clarke": "Arthur C. Clarke (Space Odyssey, Rama)",
    "clarke, arthur c.": "Arthur C. Clarke",
    "isaac asimov": "Isaac Asimov (Foundation, Robot Series)",
    "asimov, isaac": "Isaac Asimov",
    "william gibson": "William Gibson (Sprawl Trilogy)",
    "gibson, william": "William Gibson",
    "robert jordan": "Robert Jordan (Wheel of Time)",
    "jordan, robert": "Robert Jordan",
    "adrian tchaikovsky": "Adrian Tchaikovsky (Children of Time, Shadows of the Apt)",
    "tchaikovsky, adrian": "Adrian Tchaikovsky",
    "stephen king": "Stephen King (Dark Tower, Horror)",
    "king, stephen": "Stephen King",
    "c. s. lewis": "C. S. Lewis (Narnia, Space Trilogy)",
    "lewis, c. s.": "C. S. Lewis",
}

# Tier 4: Scripts and Novelizations Keywords
SCRIPTS_NOVELIZATIONS_KEYWORDS = {
    "script", "screenplay", "teleplay", "novelization", "movie tie-in", "star wars",
    "blade runner", "terminator", "jurassic park", "game of thrones script",
    "beauty and the beast", "twilight zone", "shooting script", "dialogue transcript"
}


# -----------------------------------------------------------------------------
# GRRM CORE MASTER BIBLIOGRAPHY CHECKLIST
# -----------------------------------------------------------------------------

GRRM_TARGET_BIBLIOGRAPHY = [
    # A Song of Ice and Fire Main Novels
    {"title": "A Game of Thrones", "category": "asoiaf_main", "status_required": "essential"},
    {"title": "A Clash of Kings", "category": "asoiaf_main", "status_required": "essential"},
    {"title": "A Storm of Swords", "category": "asoiaf_main", "status_required": "essential"},
    {"title": "A Feast for Crows", "category": "asoiaf_main", "status_required": "essential"},
    {"title": "A Dance with Dragons", "category": "asoiaf_main", "status_required": "essential"},
    {"title": "The Winds of Winter (Sample Chapters)", "category": "asoiaf_main", "status_required": "essential"},
    
    # Westeros Lore & Prequels
    {"title": "A Knight of the Seven Kingdoms (Dunk & Egg)", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The Hedge Knight", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The Sworn Sword", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The Mystery Knight", "category": "westeros_lore", "status_required": "essential"},
    {"title": "Fire & Blood", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The World of Ice & Fire", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The Rise of the Dragon", "category": "westeros_lore", "status_required": "essential"},
    {"title": "The Rogue Prince", "category": "westeros_lore", "status_required": "high"},
    {"title": "The Princess and the Queen", "category": "westeros_lore", "status_required": "high"},
    {"title": "The Sons of the Dragon", "category": "westeros_lore", "status_required": "high"},
    {"title": "The Lands of Ice and Fire", "category": "westeros_lore", "status_required": "high"},
    
    # Sci-Fi / Horror / Standalone Novels
    {"title": "Fevre Dream", "category": "standalone_novel", "status_required": "essential"},
    {"title": "Dying of the Light", "category": "thousand_worlds", "status_required": "essential"},
    {"title": "The Armageddon Rag", "category": "standalone_novel", "status_required": "high"},
    {"title": "Windhaven", "category": "standalone_novel", "status_required": "high"},
    {"title": "Hunter's Run", "category": "standalone_novel", "status_required": "high"},
    {"title": "Tuf Voyaging", "category": "thousand_worlds", "status_required": "essential"},
    
    # Major Short Story Collections & Anthologies
    {"title": "A Song for Lya and Other Stories", "category": "short_stories", "status_required": "high"},
    {"title": "Songs of Stars and Shadows", "category": "short_stories", "status_required": "high"},
    {"title": "Sandkings", "category": "short_stories", "status_required": "essential"},
    {"title": "Nightflyers", "category": "short_stories", "status_required": "high"},
    {"title": "Songs the Dead Men Sing", "category": "short_stories", "status_required": "high"},
    {"title": "Portraits of His Children", "category": "short_stories", "status_required": "high"},
    {"title": "Dreamsongs: A RRetrospective (Volume 1)", "category": "short_stories", "status_required": "essential"},
    {"title": "Dreamsongs: A RRetrospective (Volume 2)", "category": "short_stories", "status_required": "essential"},
    {"title": "Songs of the Dying Earth (Jack Vance Tribute, Ed. Martin & Dozois)", "category": "tribute_anthology", "status_required": "essential"},
    {"title": "Dangerous Women (Anthology)", "category": "anthology", "status_required": "high"},
    {"title": "Rogues (Anthology)", "category": "anthology", "status_required": "high"},
    {"title": "Warriors (Anthology)", "category": "anthology", "status_required": "high"},
]


# -----------------------------------------------------------------------------
# CURATION CLASSIFIER FUNCTION
# -----------------------------------------------------------------------------

def determine_curation_tier(
    author_raw: str | None,
    author_norm: str | None,
    title_raw: str | None,
    title_norm: str | None,
    file_path: str | None = None,
) -> tuple[str, str, float]:
    """Determine the curation tier, category tag, and training relevance weight.
    
    Returns:
        (curation_tier, category_tag, relevance_weight)
    """
    anorm = (author_norm or "").lower().strip()
    araw = (author_raw or "").lower().strip()
    tnorm = (title_norm or "").lower().strip()
    traw = (title_raw or "").lower().strip()
    fpath = (file_path or "").lower()

    # Check if this is a GRRM TV/Movie script
    if "beauty and the beast" in fpath or "marting (scripts)" in fpath or "martin (scripts)" in fpath:
        return ("scripts_and_novelizations", "grrm_hollywood_tv_script (Beauty and the Beast)", 0.95)

    # Check Tier 1: GRRM Core
    for grrm_key in GRRM_AUTHOR_KEYS:
        if grrm_key in anorm or grrm_key in araw:
            return ("grrm_core", "grrm_primary_canon", 1.0)

    # Also check if title is known ASOIAF / Westeros work even if author is ambiguous
    asoiaf_titles = [
        "game of thrones", "clash of kings", "storm of swords", "feast for crows",
        "dance with dragons", "knight of the seven kingdoms", "fire & blood", "fire and blood",
        "world of ice and fire", "world of ice & fire", "fevre dream", "tuf voyaging",
        "dying of the light", "armageddon rag", "sandkings"
    ]
    for aso_t in asoiaf_titles:
        if aso_t in tnorm or aso_t in traw:
            return ("grrm_core", "grrm_primary_canon", 1.0)

    # Check Tier 2: Direct Influences
    for author_pattern, influence_desc in DIRECT_INFLUENCE_AUTHORS.items():
        if author_pattern in anorm or author_pattern in araw:
            return ("grrm_direct_influence", influence_desc, 0.85)

    # Check Tier 4: Scripts & Novelizations
    for script_kw in SCRIPTS_NOVELIZATIONS_KEYWORDS:
        if script_kw in tnorm or script_kw in traw or script_kw in fpath:
            return ("scripts_and_novelizations", "screenplay_or_novelization", 0.75)

    # Check Tier 3: SFF Pillars
    for author_pattern, pillar_desc in SFF_PILLARS_AUTHORS.items():
        if author_pattern in anorm or author_pattern in araw:
            return ("sff_pillars", pillar_desc, 0.60)

    # Check for Pulp magazines & anthologies in title
    pulp_magazines = ["weird tales", "astounding", "galaxy science fiction", "fantasy & science fiction", "amazing stories", "unknown worlds"]
    for pulp in pulp_magazines:
        if pulp in tnorm or pulp in traw:
            return ("grrm_direct_influence", f"Pulp Magazine ({pulp.title()})", 0.80)

    # General / Unrelated
    return ("general_unrelated", "general_non_curated", 0.10)


# -----------------------------------------------------------------------------
# DATABASE CURATION APPLIER
# -----------------------------------------------------------------------------

def apply_curation_to_database(db: CorpusDatabase) -> dict[str, Any]:
    """Scan all books in database and tag their curation tier in books_silver table."""
    with db.connect() as conn:
        books = conn.execute(
            """
            SELECT id, author_raw, author_norm, title_raw, title_norm, file_path, file_format, is_canonical
            FROM books
            ORDER BY id
            """
        ).fetchall()

    tier_counts: dict[str, int] = {}
    canonical_tier_counts: dict[str, int] = {}

    for b in books:
        tier, tag, weight = determine_curation_tier(
            b["author_raw"], b["author_norm"], b["title_raw"], b["title_norm"], b["file_path"]
        )

        db.upsert_silver({
            "book_id": b["id"],
            "title": b["title_raw"] or b["title_norm"] or "Untitled",
            "author": b["author_raw"] or b["author_norm"] or "Unknown",
            "genres": json.dumps([tier, tag]),
            "notes": f"relevance_weight:{weight}",
            "status": "curated" if tier in ("grrm_core", "grrm_direct_influence", "sff_pillars", "scripts_and_novelizations") else "pending",
        })

        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        if b["is_canonical"]:
            canonical_tier_counts[tier] = canonical_tier_counts.get(tier, 0) + 1

    return {
        "total_books_tagged": len(books),
        "tier_breakdown_all": tier_counts,
        "tier_breakdown_canonical": canonical_tier_counts,
    }


def audit_curation(db: CorpusDatabase) -> dict[str, Any]:
    """Compare stored tier tags with the current deterministic classifier."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT b.id, b.author_raw, b.author_norm, b.title_raw, b.title_norm,
                   b.file_path, b.is_canonical, s.genres
            FROM books AS b
            LEFT JOIN books_silver AS s ON s.book_id = b.id
            ORDER BY b.id
            """
        ).fetchall()

    differences: list[dict[str, Any]] = []
    projected: dict[str, int] = {}
    canonical_projected: dict[str, int] = {}
    for row in rows:
        tier, tag, _ = determine_curation_tier(
            row["author_raw"], row["author_norm"], row["title_raw"], row["title_norm"], row["file_path"]
        )
        projected[tier] = projected.get(tier, 0) + 1
        if row["is_canonical"]:
            canonical_projected[tier] = canonical_projected.get(tier, 0) + 1

        stored_tier, stored_tag = _parse_stored_curation(row["genres"])
        if (stored_tier, stored_tag) != (tier, tag):
            differences.append(
                {
                    "book_id": row["id"],
                    "title": row["title_raw"],
                    "stored_tier": stored_tier,
                    "projected_tier": tier,
                    "stored_tag": stored_tag,
                    "projected_tag": tag,
                }
            )

    return {
        "books_scanned": len(rows),
        "differences": differences,
        "projected_tier_breakdown_all": projected,
        "projected_tier_breakdown_canonical": canonical_projected,
    }


def _parse_stored_curation(value: str | None) -> tuple[str, str]:
    if not value:
        return "", ""
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return "", value
    if isinstance(parsed, list):
        return str(parsed[0]) if parsed else "", str(parsed[1]) if len(parsed) > 1 else ""
    return "", str(parsed)


def main(argv: list[str] | None = None) -> int:
    """Preview curation changes; apply them only with an explicit flag."""
    parser = argparse.ArgumentParser(description="Audit or apply deterministic corpus curation tiers.")
    parser.add_argument("--db", default=str(inventory_db_path()), help="Inventory SQLite path")
    parser.add_argument("--apply", action="store_true", help="Write the projected tier tags to books_silver")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    args = parser.parse_args(argv)

    database = CorpusDatabase(args.db)
    result = apply_curation_to_database(database) if args.apply else audit_curation(database)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    elif args.apply:
        print(f"Tagged {result['total_books_tagged']} inventory files.")
        for tier, count in sorted(result["tier_breakdown_canonical"].items()):
            print(f"  {tier}: {count} canonical")
    else:
        print(f"Audited {result['books_scanned']} files; {len(result['differences'])} tags would change.")
        for difference in result["differences"][:20]:
            print(
                f"  #{difference['book_id']} {difference['title']}: "
                f"{difference['stored_tier'] or 'unclassified'} -> {difference['projected_tier']}"
            )
    return 0


def generate_curation_gap_analysis(db: CorpusDatabase) -> str:
    """Analyze current inventory against GRRM target bibliography and direct influence author gaps."""
    with db.connect() as conn:
        inventory_titles = [
            (row["id"], row["title_norm"] or "", row["title_raw"] or "", row["author_raw"] or "", row["file_format"])
            for row in conn.execute("SELECT id, title_norm, title_raw, author_raw, file_format FROM books WHERE is_canonical = 1").fetchall()
        ]

    # 1. Match GRRM Target Bibliography
    found_grrm: list[dict[str, Any]] = []
    missing_grrm: list[dict[str, Any]] = []

    for target in GRRM_TARGET_BIBLIOGRAPHY:
        t_clean = re.sub(r"[^\w\s]", "", target["title"].lower())
        t_words = [w for w in t_clean.split() if w not in ("a", "the", "of", "and", "in", "volume", "other", "stories")]

        match = None
        for b_id, b_tnorm, b_traw, b_araw, b_fmt in inventory_titles:
            # Check title overlap
            if all(w in (b_tnorm + " " + b_traw.lower()) for w in t_words[:2]):
                match = {"book_id": b_id, "title": b_traw, "author": b_araw, "format": b_fmt}
                break

        if match:
            found_grrm.append({**target, **match})
        else:
            missing_grrm.append(target)

    # 2. Count Influence Authors Inventory
    with db.connect() as conn:
        influence_authors_stats = conn.execute(
            """
            SELECT 
                CASE 
                    WHEN author_norm LIKE '%martin%' THEN 'George R. R. Martin'
                    WHEN author_norm LIKE '%vance%' THEN 'Jack Vance'
                    WHEN author_norm LIKE '%moorcock%' THEN 'Michael Moorcock'
                    WHEN author_norm LIKE '%howard%' THEN 'Robert E. Howard'
                    WHEN author_norm LIKE '%lovecraft%' THEN 'H. P. Lovecraft'
                    WHEN author_norm LIKE '%tolkien%' THEN 'J. R. R. Tolkien'
                    WHEN author_norm LIKE '%herbert%' THEN 'Frank Herbert'
                    WHEN author_norm LIKE '%abercrombie%' THEN 'Joe Abercrombie'
                    WHEN author_norm LIKE '%asimov%' THEN 'Isaac Asimov'
                    WHEN author_norm LIKE '%clarke%' THEN 'Arthur C. Clarke'
                    WHEN author_norm LIKE '%heinlein%' THEN 'Robert A. Heinlein'
                    WHEN author_norm LIKE '%gibson%' THEN 'William Gibson'
                    WHEN author_norm LIKE '%sanderson%' THEN 'Brandon Sanderson'
                    WHEN author_norm LIKE '%le guin%' THEN 'Ursula K. Le Guin'
                    ELSE 'Other Authors'
                END AS author_group,
                COUNT(*) AS total_canonical,
                SUM(CASE WHEN file_format = 'epub' THEN 1 ELSE 0 END) AS epub_count,
                SUM(CASE WHEN file_format = 'pdf' THEN 1 ELSE 0 END) AS pdf_count
            FROM books
            WHERE is_canonical = 1
            GROUP BY author_group
            ORDER BY total_canonical DESC
            """
        ).fetchall()

    lines = [
        "# Corpus Curation & Gap Analysis Report",
        "",
        "## Target Focus: George R. R. Martin Prediction Engine",
        "",
        "### 1. GRRM Core Canon Checklist (Present vs Missing)",
        "",
        f"**Found in Inventory:** {len(found_grrm)} titles | **Missing / Acquisition Needed:** {len(missing_grrm)} titles",
        "",
        "#### Existing in Current Inventory:",
        "| Book ID | Format | Title Found | Target Canon | Category |",
        "|---|---|---|---|---|",
    ]

    for item in found_grrm:
        lines.append(f"| {item.get('book_id', '-')} | {str(item.get('format', '')).upper()} | {item.get('title', '')} | {item['title']} | {item['category']} |")

    lines.extend([
        "",
        "#### Critical Missing Titles (Acquisition Checklist):",
        "| Target Canon | Category | Priority | Acquisition Action |",
        "|---|---|---|---|",
    ])

    for item in missing_grrm:
        lines.append(f"| **{item['title']}** | `{item['category']}` | **{item['status_required'].upper()}** | Search/Acquire EPUB |")

    lines.extend([
        "",
        "### 2. Direct Influences & Pillar Authors in Inventory",
        "| Author / Pillar Group | Canonical Works in Library | EPUBs | PDFs | Focus / Training Role |",
        "|---|---|---|---|---|",
    ])

    for row in influence_authors_stats:
        ag = row["author_group"]
        if ag != "Other Authors":
            role = "Direct Influence / Mentor" if ag in ("Jack Vance", "Michael Moorcock", "Robert E. Howard", "H. P. Lovecraft", "Frank Herbert", "George R. R. Martin") else "SFF Pillar"
            lines.append(f"| **{ag}** | {row['total_canonical']} | {row['epub_count']} | {row['pdf_count']} | {role} |")

    lines.extend([
        "",
        "### 3. Immediate Recommended Acquisition List",
        "To maximize the model's predictive and stylistic mastery of GRRM, we should acquire:",
        "1. **George R. R. Martin Gaps**: *Fire & Blood*, *The World of Ice & Fire*, *The Rise of the Dragon*, *A Dance with Dragons (standalone clean edition)*, *The Winds of Winter sample chapters*, *Wild Cards Volumes 1-5*.",
        "2. **Tad Williams**: *The Dragonbone Chair*, *Stone of Farewell*, *To Green Angel Tower* (*Memory, Sorrow, and Thorn* trilogy).",
        "3. **Maurice Druon**: *The Accursed Kings* 7-book series (*The Iron King*, *The Strangled Queen*, etc.).",
        "4. **Roger Zelazny**: *Nine Princes in Amber*, *The Guns of Avalon*, *Lord of Light*.",
        "5. **Fritz Leiber**: *Swords and Deviltry*, *Swords Against Death* (*Fafhrd and the Gray Mouser*).",
        "6. **Pulp Magazines & Anthologies**: Classic *Weird Tales*, *Astounding Stories*, and *Dangerous Women / Rogues*.",
        "7. **Movie Scripts & Novelizations**: Classic Hollywood scripts, *Game of Thrones* TV scripts, and film novelizations.",
    ])

    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
