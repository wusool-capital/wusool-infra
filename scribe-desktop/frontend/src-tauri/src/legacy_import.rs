// Brings meetings from another Scribe install into this one, which starts empty by design.
// The copy is staged, then swapped in at the next launch, before the database opens.

use std::fs;
use std::path::{Path, PathBuf};

use chrono::{DateTime, Utc};
use serde::Serialize;
use sqlx::sqlite::SqliteConnectOptions;
use sqlx::{ConnectOptions, Connection, SqlitePool};
use tauri::{AppHandle, Manager, Runtime};

const DB_FILE: &str = "meeting_minutes.sqlite";
const STAGING_DIR: &str = "legacy-import";
// Audio lives in the shared recordings folder, and models are large, so neither is copied.
const SETTINGS_FILES: [&str; 4] = [
    "diarization.json",
    "proofread.json",
    "recording_preferences.json",
    "preferences.json",
];
const CANDIDATES: [(&str, &str); 3] = [
    ("com.wusool.scribe", "WusoolScribe"),
    ("com.wusool.scribe.dev", "WusoolScribe Dev"),
    ("com.meetily.ai", "Meetily"),
];

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct LegacySource {
    pub id: String,
    pub label: String,
    pub meeting_count: i64,
    pub last_used: Option<String>,
}

/// Reaches the frontend as `{ code, message? }`.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(tag = "code", rename_all = "snake_case")]
pub enum ImportError {
    NotEmpty,
    SourceMissing,
    CopyFailed { message: String },
}

fn copy_failed(e: impl std::fmt::Display) -> ImportError {
    ImportError::CopyFailed { message: e.to_string() }
}

// Read-only, so finding or copying never changes the other app's meetings.
async fn open_read_only(db: &Path) -> Result<sqlx::SqliteConnection, sqlx::Error> {
    SqliteConnectOptions::new().filename(db).read_only(true).connect().await
}

async fn count_meetings(db: &Path) -> Result<i64, sqlx::Error> {
    let mut conn = open_read_only(db).await?;
    let (count,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM meetings").fetch_one(&mut conn).await?;
    let _ = conn.close().await;
    Ok(count)
}

fn last_used(dir: &Path) -> Option<String> {
    [DB_FILE, "meeting_minutes.sqlite-wal"]
        .iter()
        .filter_map(|name| fs::metadata(dir.join(name)).ok()?.modified().ok())
        .max()
        .map(|time| DateTime::<Utc>::from(time).to_rfc3339())
}

/// Other Scribe installs on this Mac that hold at least one meeting.
pub async fn find_sources(base: &Path, current_id: &str) -> Vec<LegacySource> {
    let mut sources = Vec::new();
    for (id, label) in CANDIDATES {
        if id == current_id {
            continue;
        }
        let dir = base.join(id);
        let db = dir.join(DB_FILE);
        if !db.exists() {
            continue;
        }
        match count_meetings(&db).await {
            Ok(count) if count > 0 => sources.push(LegacySource {
                id: id.to_string(),
                label: label.to_string(),
                meeting_count: count,
                last_used: last_used(&dir),
            }),
            Ok(_) => {}
            Err(e) => log::warn!("legacy_import: could not read {}: {e}", db.display()),
        }
    }
    sources
}

/// The copy only goes into an empty app, so nothing here is ever merged or overwritten.
pub async fn refuse_if_not_empty(pool: &SqlitePool) -> Result<(), ImportError> {
    let (count,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM meetings")
        .fetch_one(pool)
        .await
        .map_err(copy_failed)?;
    if count > 0 {
        return Err(ImportError::NotEmpty);
    }
    Ok(())
}

/// Copies the other app's database and settings into a staging folder of this app.
pub async fn stage_import(source_dir: &Path, target_dir: &Path) -> Result<i64, ImportError> {
    let source_db = source_dir.join(DB_FILE);
    if !source_db.exists() {
        return Err(ImportError::SourceMissing);
    }
    let staging = target_dir.join(STAGING_DIR);
    if staging.exists() {
        fs::remove_dir_all(&staging).map_err(copy_failed)?;
    }
    fs::create_dir_all(&staging).map_err(copy_failed)?;

    let staged_db = staging.join(DB_FILE);
    let mut conn = open_read_only(&source_db).await.map_err(copy_failed)?;
    // VACUUM INTO writes a consistent snapshot even while the other app is open.
    sqlx::query("VACUUM INTO ?")
        .bind(staged_db.to_string_lossy().to_string())
        .execute(&mut conn)
        .await
        .map_err(copy_failed)?;
    let _ = conn.close().await;

    for name in SETTINGS_FILES {
        let from = source_dir.join(name);
        if from.exists() {
            fs::copy(&from, staging.join(name)).map_err(copy_failed)?;
        }
    }
    count_meetings(&staged_db).await.map_err(copy_failed)
}

/// Swaps a staged copy into place; call before the database opens. Returns whether it did.
pub fn apply_pending_import(app_data_dir: &Path) -> bool {
    let staging = app_data_dir.join(STAGING_DIR);
    let staged_db = staging.join(DB_FILE);
    if !staged_db.exists() {
        return false;
    }
    // The current database and its WAL are moved aside, not deleted, so a failed swap loses nothing.
    let current: Vec<PathBuf> = ["", "-wal", "-shm"]
        .iter()
        .map(|suffix| app_data_dir.join(format!("{DB_FILE}{suffix}")))
        .filter(|path| path.exists())
        .collect();
    let moved = match move_aside(&current) {
        Ok(moved) => moved,
        Err(e) => {
            log::error!("legacy_import: could not set the current data aside, keeping it: {e}");
            return false;
        }
    };
    if let Err(e) = fs::rename(&staged_db, app_data_dir.join(DB_FILE)) {
        restore(&moved);
        log::error!("legacy_import: could not swap in the copy, kept the current data: {e}");
        return false;
    }
    for (_, aside) in &moved {
        let _ = fs::remove_file(aside);
    }
    for name in SETTINGS_FILES {
        let staged = staging.join(name);
        if staged.exists() {
            if let Err(e) = fs::rename(&staged, app_data_dir.join(name)) {
                log::warn!("legacy_import: kept the current {name}: {e}");
            }
        }
    }
    if let Err(e) = fs::remove_dir_all(&staging) {
        log::warn!("legacy_import: could not remove the staging folder: {e}");
    }
    log::info!("legacy_import: swapped in the copied meetings");
    true
}

fn aside_path(path: &Path) -> PathBuf {
    let mut name = path.as_os_str().to_owned();
    name.push(".pre-import");
    PathBuf::from(name)
}

/// Moves each file to `<name>.pre-import`; on any failure puts back what already moved.
fn move_aside(paths: &[PathBuf]) -> std::io::Result<Vec<(PathBuf, PathBuf)>> {
    let mut moved = Vec::new();
    for path in paths {
        let aside = aside_path(path);
        if let Err(e) = fs::rename(path, &aside) {
            restore(&moved);
            return Err(e);
        }
        moved.push((path.clone(), aside));
    }
    Ok(moved)
}

fn restore(moved: &[(PathBuf, PathBuf)]) {
    for (original, aside) in moved {
        if let Err(e) = fs::rename(aside, original) {
            log::error!("legacy_import: could not restore {}: {e}", original.display());
        }
    }
}

fn app_support_base<R: Runtime>(app: &AppHandle<R>) -> Result<PathBuf, ImportError> {
    let data_dir = app.path().app_data_dir().map_err(copy_failed)?;
    data_dir
        .parent()
        .map(Path::to_path_buf)
        .ok_or_else(|| copy_failed("the app data folder has no parent"))
}

#[tauri::command]
pub async fn legacy_data_sources<R: Runtime>(app: AppHandle<R>) -> Result<Vec<LegacySource>, ImportError> {
    let base = app_support_base(&app)?;
    Ok(find_sources(&base, &app.config().identifier).await)
}

/// Stages the copy and returns how many meetings it holds; the frontend then restarts Scribe.
#[tauri::command]
pub async fn import_legacy_data<R: Runtime>(app: AppHandle<R>, id: String) -> Result<i64, ImportError> {
    let known = CANDIDATES.iter().any(|(candidate, _)| *candidate == id);
    if !known || id == app.config().identifier {
        return Err(ImportError::SourceMissing);
    }
    let state = app
        .try_state::<crate::state::AppState>()
        .ok_or_else(|| copy_failed("Scribe's database isn't ready yet"))?;
    refuse_if_not_empty(state.db_manager.pool()).await?;
    let base = app_support_base(&app)?;
    let target = app.path().app_data_dir().map_err(copy_failed)?;
    stage_import(&base.join(&id), &target).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn setting_aside_and_restoring_keeps_the_current_database_and_its_wal() {
        let dir = tempfile::tempdir().unwrap();
        let db = dir.path().join(DB_FILE);
        let wal = dir.path().join(format!("{DB_FILE}-wal"));
        fs::write(&db, b"db").unwrap();
        fs::write(&wal, b"uncheckpointed").unwrap();

        let moved = move_aside(&[db.clone(), wal.clone()]).unwrap();
        assert!(!db.exists() && !wal.exists());
        restore(&moved);

        assert_eq!(fs::read(&db).unwrap(), b"db");
        assert_eq!(fs::read(&wal).unwrap(), b"uncheckpointed");
    }
    use sqlx::migrate::MigrateDatabase;
    use sqlx::Sqlite;

    async fn make_db(dir: &Path, meetings: usize) -> SqlitePool {
        fs::create_dir_all(dir).unwrap();
        let path = dir.join(DB_FILE).to_string_lossy().to_string();
        Sqlite::create_database(&path).await.unwrap();
        let pool = SqlitePool::connect(&path).await.unwrap();
        sqlx::migrate!("./migrations").run(&pool).await.unwrap();
        for i in 0..meetings {
            sqlx::query("INSERT INTO meetings (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)")
                .bind(format!("m{i}"))
                .bind(format!("Meeting {i}"))
                .bind("2026-12-01T10:00:00Z")
                .bind("2026-12-01T10:00:00Z")
                .execute(&pool)
                .await
                .unwrap();
            sqlx::query("INSERT INTO transcripts (id, meeting_id, transcript, timestamp) VALUES (?, ?, ?, ?)")
                .bind(format!("t{i}"))
                .bind(format!("m{i}"))
                .bind("hello")
                .bind("00:00")
                .execute(&pool)
                .await
                .unwrap();
        }
        pool
    }

    async fn rows(db: &Path, table: &str) -> i64 {
        let pool = SqlitePool::connect(&db.to_string_lossy()).await.unwrap();
        let (n,): (i64,) = sqlx::query_as(&format!("SELECT COUNT(*) FROM {table}"))
            .fetch_one(&pool)
            .await
            .unwrap();
        pool.close().await;
        n
    }

    #[tokio::test]
    async fn finds_other_installs_with_meetings_and_skips_itself_and_empty_ones() {
        let base = tempfile::tempdir().unwrap();
        make_db(&base.path().join("com.wusool.scribe"), 3).await.close().await;
        make_db(&base.path().join("com.meetily.ai"), 0).await.close().await;
        make_db(&base.path().join("com.wusool.scribe.dev"), 5).await.close().await;

        let sources = find_sources(base.path(), "com.wusool.scribe.dev").await;

        assert_eq!(sources.len(), 1);
        assert_eq!((sources[0].id.as_str(), sources[0].meeting_count), ("com.wusool.scribe", 3));
        assert_eq!(sources[0].label, "WusoolScribe");
        assert!(sources[0].last_used.is_some());
    }

    #[tokio::test]
    async fn refuses_to_copy_into_an_app_that_already_has_meetings() {
        let dir = tempfile::tempdir().unwrap();
        let full = make_db(&dir.path().join("full"), 1).await;
        let empty = make_db(&dir.path().join("empty"), 0).await;

        assert_eq!(refuse_if_not_empty(&full).await, Err(ImportError::NotEmpty));
        assert_eq!(refuse_if_not_empty(&empty).await, Ok(()));
    }

    #[tokio::test]
    async fn copies_meetings_and_settings_and_swaps_them_in_at_launch() {
        let base = tempfile::tempdir().unwrap();
        let source = base.path().join("com.wusool.scribe");
        let target = base.path().join("com.wusool.scribe.dev");
        make_db(&source, 4).await.close().await;
        fs::write(source.join("proofread.json"), r#"{"words":["Wusool"]}"#).unwrap();
        make_db(&target, 0).await.close().await;
        fs::write(target.join(format!("{DB_FILE}-wal")), b"stale").unwrap();

        let copied = stage_import(&source, &target).await.unwrap();
        assert_eq!(copied, 4);
        assert!(apply_pending_import(&target));
        // The old write-ahead log belonged to the replaced database.
        assert_ne!(fs::read(target.join(format!("{DB_FILE}-wal"))).ok(), Some(b"stale".to_vec()));

        assert_eq!(rows(&target.join(DB_FILE), "meetings").await, 4);
        assert_eq!(rows(&target.join(DB_FILE), "transcripts").await, 4);
        assert_eq!(fs::read_to_string(target.join("proofread.json")).unwrap(), r#"{"words":["Wusool"]}"#);
        assert!(!target.join(STAGING_DIR).exists());
        // The other app's meetings are untouched.
        assert_eq!(rows(&source.join(DB_FILE), "meetings").await, 4);
    }

    #[tokio::test]
    async fn a_missing_source_is_reported() {
        let base = tempfile::tempdir().unwrap();
        let result = stage_import(&base.path().join("nowhere"), &base.path().join("target")).await;
        assert_eq!(result, Err(ImportError::SourceMissing));
    }

    #[test]
    fn nothing_staged_means_nothing_swapped() {
        let dir = tempfile::tempdir().unwrap();
        assert!(!apply_pending_import(dir.path()));
    }
}
