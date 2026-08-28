/**
 * Express REST API for Corpus Inventory & Silver Enriched Dataset
 * 
 * Provides endpoints for searching, filtering by:
 * - author
 * - publish date / range
 * - number of pages
 * - number of tokens
 * - format / canonical / silver status
 */

const express = require('express');
const cors = require('cors');
const path = require('path');
const fs = require('fs');

const app = express();
const PORT = process.env.PORT || 3000;

// Resolve database path
const defaultDataRoot = process.env.CORPUS_DATA_ROOT ||
  (process.platform === 'win32'
    ? 'D:\\Data\\book-corpus-pipeline'
    : path.resolve(__dirname, '..', 'data'));
const defaultDbPath = path.join(defaultDataRoot, 'inventory', 'corpus_inventory.db');
const dbPath = process.env.CORPUS_DB || defaultDbPath;

let db;
try {
  const Database = require('better-sqlite3');
  db = new Database(dbPath, { fileMustExist: false });
  db.pragma('journal_mode = WAL');
  db.pragma('foreign_keys = ON');
  console.log(`[DB] Connected to SQLite database at: ${dbPath}`);
} catch (err) {
  console.error(`[DB Error] Failed to open SQLite database at ${dbPath}:`, err.message);
}

// Middleware
app.use(cors());
app.use(express.json());

// Helper: check sqlite-vec extension or vector tables
function checkVectorExtension() {
  if (!db) return { available: false, error: 'Database not connected' };
  try {
    const tableCheck = db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name='book_embeddings'").get();
    return {
      available: true,
      vectorTableExists: !!tableCheck,
      dbPath: dbPath
    };
  } catch (err) {
    return {
      available: false,
      error: err.message
    };
  }
}

/**
 * Health check & status
 */
app.get('/api/health', (req, res) => {
  if (!db) {
    return res.status(500).json({ status: 'error', message: 'Database not connected' });
  }
  try {
    const bookCount = db.prepare('SELECT COUNT(*) AS count FROM books').get().count;
    const silverCount = db.prepare('SELECT COUNT(*) AS count FROM books_silver').get().count;
    res.json({
      status: 'ok',
      database: dbPath,
      booksCount: bookCount,
      silverRecordsCount: silverCount,
      vectorExtension: checkVectorExtension()
    });
  } catch (err) {
    res.status(500).json({ status: 'error', error: err.message });
  }
});

/**
 * Global stats overview
 */
app.get('/api/stats', (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });
  try {
    const stats = db.prepare(`
      SELECT 
        COUNT(*) AS total_items,
        SUM(CASE WHEN is_canonical = 1 THEN 1 ELSE 0 END) AS canonical_books,
        SUM(CASE WHEN file_format = 'epub' THEN 1 ELSE 0 END) AS epub_items,
        SUM(CASE WHEN file_format = 'pdf' THEN 1 ELSE 0 END) AS pdf_items,
        SUM(CASE WHEN needs_llm_refine = 1 THEN 1 ELSE 0 END) AS pending_refinement,
        SUM(CASE WHEN is_canonical = 0 AND dedup_group_id IS NOT NULL THEN 1 ELSE 0 END) AS alternate_editions
      FROM books
    `).get();

    const silverStats = db.prepare(`
      SELECT 
        COUNT(*) AS silver_records,
        SUM(page_count) AS total_pages,
        SUM(token_count) AS total_tokens,
        AVG(page_count) AS avg_pages,
        AVG(token_count) AS avg_tokens,
        SUM(CASE WHEN ocr_applied = 1 THEN 1 ELSE 0 END) AS ocr_processed
      FROM books_silver
    `).get();

    res.json({
      bronze: {
        total_items: stats.total_items || 0,
        canonical_books: stats.canonical_books || 0,
        epub_items: stats.epub_items || 0,
        pdf_items: stats.pdf_items || 0,
        pending_refinement: stats.pending_refinement || 0,
        alternate_editions: stats.alternate_editions || 0
      },
      silver: {
        silver_records: silverStats.silver_records || 0,
        total_pages: silverStats.total_pages || 0,
        total_tokens: silverStats.total_tokens || 0,
        avg_pages: Math.round(silverStats.avg_pages || 0),
        avg_tokens: Math.round(silverStats.avg_tokens || 0),
        ocr_processed: silverStats.ocr_processed || 0
      },
      vector: checkVectorExtension()
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

/**
 * GET /api/books
 * Filter and query catalog by author, date, number of pages, number of tokens, format, canonical status, etc.
 */
app.get('/api/books', (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });

  try {
    const {
      author,
      title,
      date_from,
      date_to,
      min_pages,
      max_pages,
      min_tokens,
      max_tokens,
      format,
      canonical,
      has_silver,
      status,
      tier,
      limit = 50,
      offset = 0,
      sort_by = 'id',
      order = 'asc'
    } = req.query;

    const clauses = [];
    const params = [];

    const validTiers = new Set([
      'grrm_core',
      'grrm_direct_influence',
      'sff_pillars',
      'scripts_and_novelizations',
      'general_unrelated'
    ]);

    if (tier) {
      const requestedTier = String(tier).toLowerCase().trim();
      if (!validTiers.has(requestedTier)) {
        return res.status(400).json({ error: 'Unsupported curation tier' });
      }
      // Tiers live in the JSON-array ``genres`` field.  SQLite LIKE keeps
      // this compatible with databases created without JSON1 support.
      clauses.push("LOWER(COALESCE(s.genres, '')) LIKE ?");
      params.push(`%"${requestedTier}"%`);
    }

    if (author) {
      clauses.push('(b.author_norm LIKE ? OR b.author_raw LIKE ? OR s.author LIKE ?)');
      const pat = `%${author.toLowerCase().trim()}%`;
      params.push(pat, `%${author.trim()}%`, `%${author.trim()}%`);
    }

    if (title) {
      clauses.push('(b.title_norm LIKE ? OR b.title_raw LIKE ? OR s.title LIKE ?)');
      const pat = `%${title.toLowerCase().trim()}%`;
      params.push(pat, `%${title.trim()}%`, `%${title.trim()}%`);
    }

    if (date_from) {
      clauses.push('COALESCE(s.publish_date, b.publish_date) >= ?');
      params.push(String(date_from));
    }

    if (date_to) {
      clauses.push('COALESCE(s.publish_date, b.publish_date) <= ?');
      params.push(String(date_to));
    }

    if (min_pages !== undefined) {
      clauses.push('s.page_count >= ?');
      params.push(parseInt(min_pages, 10));
    }

    if (max_pages !== undefined) {
      clauses.push('s.page_count <= ?');
      params.push(parseInt(max_pages, 10));
    }

    if (min_tokens !== undefined) {
      clauses.push('s.token_count >= ?');
      params.push(parseInt(min_tokens, 10));
    }

    if (max_tokens !== undefined) {
      clauses.push('s.token_count <= ?');
      params.push(parseInt(max_tokens, 10));
    }

    if (format) {
      clauses.push('b.file_format = ?');
      params.push(format.toLowerCase().trim().replace(/^\./, ''));
    }

    if (canonical !== undefined) {
      const isCanon = canonical === 'true' || canonical === '1';
      clauses.push('b.is_canonical = ?');
      params.push(isCanon ? 1 : 0);
    }

    if (has_silver !== undefined) {
      if (has_silver === 'true' || has_silver === '1') {
        clauses.push('s.id IS NOT NULL');
      } else {
        clauses.push('s.id IS NULL');
      }
    }

    if (status) {
      clauses.push('s.status = ?');
      params.push(status);
    }

    const whereClause = clauses.length > 0 ? `WHERE ${clauses.join(' AND ')}` : '';

    // Sorting
    const sortFieldMap = {
      id: 'b.id',
      title: 'COALESCE(s.title, b.title_raw, b.title_norm)',
      author: 'COALESCE(s.author, b.author_raw, b.author_norm)',
      publish_date: 'COALESCE(s.publish_date, b.publish_date)',
      pages: 's.page_count',
      tokens: 's.token_count',
      size: 'b.file_size'
    };
    const sortCol = sortFieldMap[sort_by] || 'b.id';
    const sortDir = order.toLowerCase() === 'desc' ? 'DESC' : 'ASC';

    // Count query
    const countSql = `
      SELECT COUNT(*) AS total
      FROM books b
      LEFT JOIN books_silver s ON b.id = s.book_id
      ${whereClause}
    `;
    const totalCount = db.prepare(countSql).get(...params).total;

    // Data query
    const dataSql = `
      SELECT 
        b.id AS book_id,
        b.file_path,
        b.file_name,
        b.file_size,
        b.file_format,
        b.file_hash,
        b.author_raw,
        b.author_norm,
        b.title_raw,
        b.title_norm,
        b.subtitle AS bronze_subtitle,
        b.series AS bronze_series,
        b.series_order AS bronze_series_order,
        b.edition AS bronze_edition,
        b.publish_date AS bronze_publish_date,
        b.publisher AS bronze_publisher,
        b.language AS bronze_language,
        b.isbn AS bronze_isbn,
        b.source,
        b.rights_notes,
        b.is_canonical,
        b.dedup_group_id,
        b.needs_llm_refine,
        b.created_at AS bronze_created_at,
        s.id AS silver_id,
        COALESCE(s.title, b.title_raw, b.title_norm) AS title,
        COALESCE(s.author, b.author_raw, b.author_norm) AS author,
        COALESCE(s.series, b.series) AS series,
        COALESCE(s.series_order, b.series_order) AS series_order,
        COALESCE(s.edition, b.edition) AS edition,
        COALESCE(s.publish_date, b.publish_date) AS publish_date,
        COALESCE(s.publisher, b.publisher) AS publisher,
        COALESCE(s.language, b.language) AS language,
        COALESCE(s.isbn, b.isbn) AS isbn,
        s.description,
        s.genres,
        s.subjects,
        s.page_count,
        s.word_count,
        s.token_count,
        s.chapter_count,
        s.quality_score,
        s.reading_level,
        s.ocr_applied,
        s.extracted_text_path,
        s.content_hash,
        s.status AS silver_status,
        s.enrichment_source,
        s.updated_at AS silver_updated_at
      FROM books b
      LEFT JOIN books_silver s ON b.id = s.book_id
      ${whereClause}
      ORDER BY ${sortCol} ${sortDir}
      LIMIT ? OFFSET ?
    `;

    const limitVal = Math.min(Math.max(parseInt(limit, 10) || 50, 1), 500);
    const offsetVal = Math.max(parseInt(offset, 10) || 0, 0);

    const rows = db.prepare(dataSql).all(...params, limitVal, offsetVal);

    res.json({
      total: totalCount,
      limit: limitVal,
      offset: offsetVal,
      count: rows.length,
      data: rows
    });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

/**
 * GET /api/books/:id
 * Detailed book record with full bronze metadata and silver enriched data
 */
app.get('/api/books/:id', (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });

  try {
    const bookId = parseInt(req.params.id, 10);
    const sql = `
      SELECT 
        b.id AS book_id,
        b.file_path,
        b.file_name,
        b.file_size,
        b.file_format,
        b.file_hash,
        b.author_raw,
        b.author_norm,
        b.title_raw,
        b.title_norm,
        b.subtitle AS bronze_subtitle,
        b.series AS bronze_series,
        b.series_order AS bronze_series_order,
        b.edition AS bronze_edition,
        b.publish_date AS bronze_publish_date,
        b.publisher AS bronze_publisher,
        b.language AS bronze_language,
        b.isbn AS bronze_isbn,
        b.source,
        b.rights_notes,
        b.is_canonical,
        b.dedup_group_id,
        b.needs_llm_refine,
        b.metadata_json,
        b.created_at AS bronze_created_at,
        b.updated_at AS bronze_updated_at,
        s.id AS silver_id,
        COALESCE(s.title, b.title_raw, b.title_norm) AS title,
        COALESCE(s.author, b.author_raw, b.author_norm) AS author,
        COALESCE(s.series, b.series) AS series,
        COALESCE(s.series_order, b.series_order) AS series_order,
        COALESCE(s.edition, b.edition) AS edition,
        COALESCE(s.publish_date, b.publish_date) AS publish_date,
        COALESCE(s.publisher, b.publisher) AS publisher,
        COALESCE(s.language, b.language) AS language,
        COALESCE(s.isbn, b.isbn) AS isbn,
        s.description,
        s.genres,
        s.subjects,
        s.table_of_contents,
        s.page_count,
        s.word_count,
        s.token_count,
        s.chapter_count,
        s.quality_score,
        s.reading_level,
        s.ocr_applied,
        s.extracted_text_path,
        s.content_hash,
        s.status AS silver_status,
        s.enrichment_source,
        s.notes AS silver_notes,
        s.created_at AS silver_created_at,
        s.updated_at AS silver_updated_at
      FROM books b
      LEFT JOIN books_silver s ON b.id = s.book_id
      WHERE b.id = ?
    `;

    const row = db.prepare(sql).get(bookId);
    if (!row) {
      return res.status(404).json({ error: `Book with ID ${bookId} not found` });
    }

    // Parse metadata_json
    try {
      row.metadata_json = JSON.parse(row.metadata_json || '{}');
    } catch {
      row.metadata_json = {};
    }

    res.json(row);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

/**
 * GET /api/authors
 * List distinct authors with aggregate metrics
 */
app.get('/api/authors', (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });

  try {
    const { limit = 100, offset = 0 } = req.query;
    const sql = `
      SELECT 
        COALESCE(NULLIF(TRIM(author_norm), ''), TRIM(author_raw), 'Unknown') AS author_name,
        COUNT(*) AS total_books,
        SUM(CASE WHEN is_canonical = 1 THEN 1 ELSE 0 END) AS canonical_books,
        SUM(CASE WHEN file_format = 'epub' THEN 1 ELSE 0 END) AS epub_count,
        SUM(CASE WHEN file_format = 'pdf' THEN 1 ELSE 0 END) AS pdf_count
      FROM books
      GROUP BY author_name
      ORDER BY total_books DESC, author_name ASC
      LIMIT ? OFFSET ?
    `;
    const rows = db.prepare(sql).all(parseInt(limit, 10) || 100, parseInt(offset, 10) || 0);
    res.json({ count: rows.length, data: rows });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

/**
 * GET /api/silver
 * Query silver enriched records
 */
app.get('/api/silver', (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });

  try {
    const { author, status, min_pages, max_pages, min_tokens, max_tokens, limit = 50, offset = 0 } = req.query;
    const clauses = [];
    const params = [];

    if (author) {
      clauses.push('author LIKE ?');
      params.push(`%${author.trim()}%`);
    }
    if (status) {
      clauses.push('status = ?');
      params.push(status);
    }
    if (min_pages !== undefined) {
      clauses.push('page_count >= ?');
      params.push(parseInt(min_pages, 10));
    }
    if (max_pages !== undefined) {
      clauses.push('page_count <= ?');
      params.push(parseInt(max_pages, 10));
    }
    if (min_tokens !== undefined) {
      clauses.push('token_count >= ?');
      params.push(parseInt(min_tokens, 10));
    }
    if (max_tokens !== undefined) {
      clauses.push('token_count <= ?');
      params.push(parseInt(max_tokens, 10));
    }

    const whereClause = clauses.length > 0 ? `WHERE ${clauses.join(' AND ')}` : '';
    const sql = `
      SELECT * FROM books_silver
      ${whereClause}
      ORDER BY id ASC
      LIMIT ? OFFSET ?
    `;
    const rows = db.prepare(sql).all(...params, parseInt(limit, 10) || 50, parseInt(offset, 10) || 0);
    res.json({ count: rows.length, data: rows });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

/**
 * POST /api/silver or PUT /api/silver/:bookId
 * Upsert enriched silver record
 */
const upsertSilverHandler = (req, res) => {
  if (!db) return res.status(500).json({ error: 'Database not connected' });

  try {
    const bookId = parseInt(req.params.bookId || req.body.book_id, 10);
    if (!bookId) {
      return res.status(400).json({ error: 'book_id is required' });
    }

    // Verify book exists in bronze table
    const book = db.prepare('SELECT * FROM books WHERE id = ?').get(bookId);
    if (!book) {
      return res.status(404).json({ error: `Base book with ID ${bookId} does not exist in inventory` });
    }

    const data = {
      book_id: bookId,
      canonical_id: req.body.canonical_id !== undefined ? req.body.canonical_id : book.id,
      title: req.body.title || book.title_raw || book.title_norm || 'Untitled',
      subtitle: req.body.subtitle || book.subtitle || null,
      author: req.body.author || book.author_raw || book.author_norm || 'Unknown',
      series: req.body.series || book.series || null,
      series_order: req.body.series_order !== undefined ? req.body.series_order : book.series_order,
      edition: req.body.edition || book.edition || null,
      publish_date: req.body.publish_date || book.publish_date || null,
      publisher: req.body.publisher || book.publisher || null,
      language: req.body.language || book.language || 'en',
      isbn: req.body.isbn || book.isbn || null,
      description: req.body.description || null,
      genres: typeof req.body.genres === 'object' ? JSON.stringify(req.body.genres) : (req.body.genres || null),
      subjects: typeof req.body.subjects === 'object' ? JSON.stringify(req.body.subjects) : (req.body.subjects || null),
      table_of_contents: typeof req.body.table_of_contents === 'object' ? JSON.stringify(req.body.table_of_contents) : (req.body.table_of_contents || null),
      page_count: req.body.page_count !== undefined ? parseInt(req.body.page_count, 10) : null,
      word_count: req.body.word_count !== undefined ? parseInt(req.body.word_count, 10) : null,
      token_count: req.body.token_count !== undefined ? parseInt(req.body.token_count, 10) : null,
      chapter_count: req.body.chapter_count !== undefined ? parseInt(req.body.chapter_count, 10) : null,
      quality_score: req.body.quality_score !== undefined ? parseFloat(req.body.quality_score) : null,
      reading_level: req.body.reading_level || null,
      ocr_applied: req.body.ocr_applied ? 1 : 0,
      extracted_text_path: req.body.extracted_text_path || null,
      content_hash: req.body.content_hash || null,
      status: req.body.status || 'enriched',
      enrichment_source: req.body.enrichment_source || 'api_rest',
      notes: req.body.notes || null
    };

    const sql = `
      INSERT INTO books_silver (
        book_id, canonical_id, title, subtitle, author, series, series_order,
        edition, publish_date, publisher, language, isbn, description, genres,
        subjects, table_of_contents, page_count, word_count, token_count,
        chapter_count, quality_score, reading_level, ocr_applied,
        extracted_text_path, content_hash, status, enrichment_source, notes
      ) VALUES (
        @book_id, @canonical_id, @title, @subtitle, @author, @series, @series_order,
        @edition, @publish_date, @publisher, @language, @isbn, @description, @genres,
        @subjects, @table_of_contents, @page_count, @word_count, @token_count,
        @chapter_count, @quality_score, @reading_level, @ocr_applied,
        @extracted_text_path, @content_hash, @status, @enrichment_source, @notes
      )
      ON CONFLICT(book_id) DO UPDATE SET
        title = excluded.title,
        subtitle = excluded.subtitle,
        author = excluded.author,
        series = excluded.series,
        series_order = excluded.series_order,
        edition = excluded.edition,
        publish_date = excluded.publish_date,
        publisher = excluded.publisher,
        language = excluded.language,
        isbn = excluded.isbn,
        description = excluded.description,
        genres = excluded.genres,
        subjects = excluded.subjects,
        table_of_contents = excluded.table_of_contents,
        page_count = excluded.page_count,
        word_count = excluded.word_count,
        token_count = excluded.token_count,
        chapter_count = excluded.chapter_count,
        quality_score = excluded.quality_score,
        reading_level = excluded.reading_level,
        ocr_applied = excluded.ocr_applied,
        extracted_text_path = excluded.extracted_text_path,
        content_hash = excluded.content_hash,
        status = excluded.status,
        enrichment_source = excluded.enrichment_source,
        notes = excluded.notes,
        updated_at = CURRENT_TIMESTAMP
    `;

    db.prepare(sql).run(data);
    const updated = db.prepare('SELECT * FROM books_silver WHERE book_id = ?').get(bookId);
    res.json({ message: 'Silver record upserted successfully', data: updated });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
};

app.post('/api/silver', upsertSilverHandler);
app.put('/api/silver/:bookId', upsertSilverHandler);

// Vector status endpoint
app.get('/api/vector/status', (req, res) => {
  res.json(checkVectorExtension());
});

// Start server if run directly
if (require.main === module) {
  app.listen(PORT, () => {
    console.log(`[Express API] Server running at http://localhost:${PORT}`);
    console.log(`[Express API] Endpoints:`);
    console.log(`  - GET  /api/health`);
    console.log(`  - GET  /api/stats`);
    console.log(`  - GET  /api/books (params: author, title, date_from, date_to, min_pages, max_pages, min_tokens, max_tokens, format, canonical, tier)`);
    console.log(`  - GET  /api/books/:id`);
    console.log(`  - GET  /api/authors`);
    console.log(`  - GET  /api/silver`);
    console.log(`  - POST /api/silver`);
    console.log(`  - PUT  /api/silver/:bookId`);
    console.log(`  - GET  /api/vector/status`);
  });
}

module.exports = app;
