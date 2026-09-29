use std::{
    collections::BTreeMap,
    fs,
    path::{Component, Path, PathBuf},
    sync::LazyLock,
};

use gix::bstr::ByteSlice;
use ignore::WalkBuilder;
use pyo3::prelude::*;
use regex::Regex;

const WALK_ENTRY_LIMIT: usize = 250_000;

#[pyclass(get_all)]
#[derive(Clone, Debug)]
pub struct RepositorySnapshot {
    pub root: String,
    pub head: Option<String>,
    pub git_dir: Option<String>,
    pub git_common_dir: Option<String>,
    pub checkout_kind: String,
    pub paths: Vec<String>,
    pub sizes: Vec<u64>,
    pub errors: Vec<String>,
}

impl RepositorySnapshot {
    fn error(root: String, code: impl Into<String>) -> Self {
        Self {
            root,
            head: None,
            git_dir: None,
            git_common_dir: None,
            checkout_kind: "unknown".to_owned(),
            paths: Vec::new(),
            sizes: Vec::new(),
            errors: vec![code.into()],
        }
    }
}

fn safe_regular_file(root: &Path, relative: &Path) -> Option<u64> {
    if relative.is_absolute()
        || relative.components().any(|part| {
            matches!(
                part,
                Component::ParentDir | Component::RootDir | Component::Prefix(_)
            )
        })
    {
        return None;
    }

    let mut current = root.to_path_buf();
    for component in relative.components() {
        current.push(component.as_os_str());
        let metadata = fs::symlink_metadata(&current).ok()?;
        if metadata.file_type().is_symlink() {
            return None;
        }
    }

    let metadata = fs::metadata(current).ok()?;
    metadata.is_file().then_some(metadata.len())
}

fn snapshot_one(input: &str, max_candidates: usize) -> RepositorySnapshot {
    let input_path = Path::new(input);
    let canonical = match fs::canonicalize(input_path) {
        Ok(path) if path.is_dir() => path,
        _ => return RepositorySnapshot::error(input.to_owned(), "repository_root_unavailable"),
    };
    let display_root = canonical.to_string_lossy().into_owned();

    let repo = match gix::open(&canonical) {
        Ok(repo) => repo,
        Err(_) => return RepositorySnapshot::error(display_root, "git_repository_unavailable"),
    };
    let Some(worktree_root) = repo.workdir() else {
        return RepositorySnapshot::error(display_root, "bare_repository_unsupported");
    };
    let worktree_root = match fs::canonicalize(worktree_root) {
        Ok(path) => path,
        Err(_) => return RepositorySnapshot::error(display_root, "worktree_root_unavailable"),
    };
    let git_dir = repo.git_dir().to_string_lossy().into_owned();
    let common_dir = repo.common_dir().to_string_lossy().into_owned();
    let checkout_kind = if repo.git_dir() == repo.common_dir() {
        "primary"
    } else {
        "linked-worktree"
    };
    let head = match repo.head() {
        Ok(head) => head.id().map(|id| id.to_string()),
        Err(_) => None,
    };
    let mut errors = Vec::new();
    if head.is_none() {
        errors.push("head_unavailable_or_unborn".to_owned());
    }

    let index_file = match repo.open_index() {
        Ok(index) => index,
        Err(_) => return RepositorySnapshot::error(display_root, "git_index_unavailable"),
    };
    let (index, _) = index_file.into_parts();
    let mut candidates = BTreeMap::<String, u64>::new();
    let mut non_utf8_paths = 0usize;
    for (_, relative) in
        index.entries_with_paths_by_filter_map(|path, _entry| match path.to_str() {
            Ok(path) => Some(PathBuf::from(path)),
            Err(_) => {
                non_utf8_paths += 1;
                None
            }
        })
    {
        if let Some(size) = safe_regular_file(&worktree_root, &relative) {
            candidates.insert(relative.to_string_lossy().replace('\\', "/"), size);
            if candidates.len() > max_candidates {
                return RepositorySnapshot::error(display_root, "candidate_limit_exceeded");
            }
        }
    }
    if non_utf8_paths > 0 {
        errors.push("tracked_path_not_utf8".to_owned());
    }

    let mut walk = WalkBuilder::new(&worktree_root);
    walk.standard_filters(false)
        .current_dir(worktree_root.clone())
        .hidden(false)
        .git_ignore(true)
        .git_global(true)
        .git_exclude(true)
        .parents(true)
        .require_git(true)
        .follow_links(false)
        .filter_entry({
            let root = worktree_root.clone();
            move |entry| {
                let is_directory = entry.file_type().is_some_and(|kind| kind.is_dir());
                if entry.file_name() == ".git" && is_directory {
                    return false;
                }
                !(is_directory && entry.path() != root && entry.path().join(".git").exists())
            }
        })
        .max_depth(Some(64));
    let mut visited = 0usize;
    for entry in walk.build() {
        visited += 1;
        if visited > WALK_ENTRY_LIMIT {
            errors.push("walk_entry_limit_exceeded".to_owned());
            break;
        }
        let entry = match entry {
            Ok(entry) => entry,
            Err(_) => {
                errors.push("untracked_walk_incomplete".to_owned());
                continue;
            }
        };
        let path = entry.path();
        if path == worktree_root {
            continue;
        }
        let Ok(relative) = path.strip_prefix(&worktree_root) else {
            errors.push("walker_path_outside_repository".to_owned());
            continue;
        };
        if !entry.file_type().is_some_and(|kind| kind.is_file()) {
            continue;
        }
        let Some(size) = safe_regular_file(&worktree_root, relative) else {
            continue;
        };
        let key = relative.to_string_lossy().replace('\\', "/");
        candidates.entry(key).or_insert(size);
        if candidates.len() > max_candidates {
            return RepositorySnapshot::error(display_root, "candidate_limit_exceeded");
        }
    }

    let (paths, sizes): (Vec<_>, Vec<_>) = candidates.into_iter().unzip();
    RepositorySnapshot {
        root: worktree_root.to_string_lossy().into_owned(),
        head,
        git_dir: Some(git_dir),
        git_common_dir: Some(common_dir),
        checkout_kind: checkout_kind.to_owned(),
        paths,
        sizes,
        errors,
    }
}

/// Acquire metadata and candidate paths for many repositories in one Python/Rust call.
#[pyfunction]
fn snapshot_batch_inner(
    roots: Vec<String>,
    max_candidates: usize,
    workers: usize,
) -> Vec<RepositorySnapshot> {
    if roots.is_empty() {
        return Vec::new();
    }
    let worker_count = workers.clamp(1, 4).min(roots.len());
    let chunk_size = roots.len().div_ceil(worker_count);
    std::thread::scope(|scope| {
        let chunks = roots
            .chunks(chunk_size)
            .map(<[String]>::to_vec)
            .collect::<Vec<_>>();
        let workers = chunks
            .iter()
            .cloned()
            .map(|chunk| {
                scope.spawn(move || {
                    chunk
                        .into_iter()
                        .map(|root| snapshot_one(&root, max_candidates))
                        .collect::<Vec<_>>()
                })
            })
            .collect::<Vec<_>>();
        let mut snapshots = Vec::with_capacity(roots.len());
        for (chunk, worker) in roots.chunks(chunk_size).zip(workers) {
            match worker.join() {
                Ok(results) => snapshots.extend(results),
                Err(_) => snapshots.extend(chunk.iter().map(|root| {
                    RepositorySnapshot::error(root.clone(), "snapshot_worker_panicked")
                })),
            }
        }
        snapshots
    })
}

/// Acquire metadata and candidate paths for many repositories in one Python/Rust call.
#[pyfunction]
fn snapshot_batch(
    py: Python<'_>,
    roots: Vec<String>,
    max_candidates: usize,
    workers: usize,
) -> Vec<RepositorySnapshot> {
    py.allow_threads(|| snapshot_batch_inner(roots, max_candidates, workers))
}

static TOKEN_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\b(?:gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,})",
    )
    .expect("valid token regex")
});

static URL_CRED_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(https?://)[^\s/@]+:[^\s/@]+@").expect("valid url credentials regex")
});

static BEARER_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)(bearer\s+)[A-Za-z0-9_.-]{16,}").expect("valid bearer regex")
});

static SECRET_ASSIGN_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?im)^([^\n]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|private[_-]?key)[^\n]{0,40}[:=])[^\n]+$")
        .expect("valid secret assignment regex")
});

static PRIVATE_KEY_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?s)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----")
        .expect("valid private key regex")
});

pub fn redact(text: &str) -> String {
    let text = TOKEN_RE.replace_all(text, "[REDACTED]");
    let text = URL_CRED_RE.replace_all(&text, "${1}[REDACTED]@");
    let text = BEARER_RE.replace_all(&text, "${1}[REDACTED]");
    let text = SECRET_ASSIGN_RE.replace_all(&text, "${1} [REDACTED]");
    let text = PRIVATE_KEY_RE.replace_all(&text, "[REDACTED PRIVATE KEY]");
    text.into_owned()
}

/// Redact secrets in a single text string.
#[pyfunction]
fn redact_text(text: &str) -> String {
    redact(text)
}

/// Redact secrets in a batch of texts in parallel.
#[pyfunction]
fn redact_batch(py: Python<'_>, texts: Vec<String>) -> Vec<String> {
    py.allow_threads(|| {
        if texts.len() <= 4 {
            texts.iter().map(|s| redact(s)).collect()
        } else {
            let worker_count = 4.min(texts.len());
            let chunk_size = texts.len().div_ceil(worker_count);
            std::thread::scope(|scope| {
                let workers: Vec<_> = texts
                    .chunks(chunk_size)
                    .map(|chunk| {
                        scope.spawn(move || chunk.iter().map(|s| redact(s)).collect::<Vec<_>>())
                    })
                    .collect();
                let mut results = Vec::with_capacity(texts.len());
                for worker in workers {
                    if let Ok(res) = worker.join() {
                        results.extend(res);
                    }
                }
                results
            })
        }
    })
}

#[pymodule]
fn search_snapshot_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<RepositorySnapshot>()?;
    module.add_function(wrap_pyfunction!(snapshot_batch, module)?)?;
    module.add_function(wrap_pyfunction!(redact_text, module)?)?;
    module.add_function(wrap_pyfunction!(redact_batch, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, process::Command};
    use tempfile::TempDir;

    fn git(root: &Path, args: &[&str]) {
        let result = Command::new("git")
            .arg("-C")
            .arg(root)
            .args(args)
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .output()
            .expect("git is available for fixture setup");
        assert!(
            result.status.success(),
            "git {:?}: {}",
            args,
            String::from_utf8_lossy(&result.stderr)
        );
    }

    fn repository() -> TempDir {
        let temp = TempDir::new().expect("temporary directory");
        git(temp.path(), &["init", "-q", "-b", "main"]);
        git(temp.path(), &["config", "user.name", "Snapshot Test"]);
        git(
            temp.path(),
            &["config", "user.email", "snapshot@example.test"],
        );
        fs::write(temp.path().join("tracked.md"), "tracked\n").unwrap();
        git(temp.path(), &["add", "tracked.md"]);
        git(temp.path(), &["commit", "-qm", "initial"]);
        temp
    }

    #[test]
    fn unions_index_and_non_ignored_untracked_paths() {
        let temp = repository();
        fs::write(temp.path().join("new.txt"), "new\n").unwrap();
        fs::write(temp.path().join(".gitignore"), "ignored.txt\n").unwrap();
        fs::write(temp.path().join("ignored.txt"), "ignored\n").unwrap();

        let result = snapshot_one(temp.path().to_str().unwrap(), 100);
        assert!(result.errors.is_empty(), "{:?}", result.errors);
        assert_eq!(result.paths, vec![".gitignore", "new.txt", "tracked.md"]);
        assert_eq!(result.paths.len(), result.sizes.len());
        assert_eq!(result.checkout_kind, "primary");
    }

    #[cfg(unix)]
    #[test]
    fn excludes_symlink_files_and_symlink_ancestors() {
        use std::os::unix::fs::symlink;
        let temp = repository();
        fs::write(temp.path().join("real.md"), "real\n").unwrap();
        symlink("real.md", temp.path().join("alias.md")).unwrap();
        fs::create_dir(temp.path().join("private")).unwrap();
        symlink("private", temp.path().join("alias-dir")).unwrap();
        git(temp.path(), &["add", "real.md", "alias.md", "private"]);

        let result = snapshot_one(temp.path().to_str().unwrap(), 100);
        assert!(result.errors.is_empty(), "{:?}", result.errors);
        assert!(result.paths.contains(&"real.md".to_owned()));
        assert!(!result.paths.contains(&"alias.md".to_owned()));
        assert!(!result
            .paths
            .iter()
            .any(|path| path.starts_with("alias-dir/")));
    }

    #[test]
    fn linked_worktree_provenance_points_to_common_git_directory() {
        let temp = repository();
        let linked = temp.path().join("linked");
        let result = Command::new("git")
            .arg("-C")
            .arg(temp.path())
            .args([
                "worktree",
                "add",
                "-q",
                "-b",
                "linked",
                linked.to_str().unwrap(),
            ])
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );

        let result = snapshot_one(linked.to_str().unwrap(), 100);
        assert!(result.errors.is_empty(), "{:?}", result.errors);
        assert_eq!(result.checkout_kind, "linked-worktree");
        assert_ne!(result.git_dir, result.git_common_dir);
    }

    #[test]
    fn reports_non_git_roots_and_candidate_budget_failures() {
        let empty = TempDir::new().unwrap();
        assert_eq!(
            snapshot_one(empty.path().to_str().unwrap(), 100).errors,
            vec!["git_repository_unavailable"]
        );

        let temp = repository();
        fs::write(temp.path().join("new.txt"), "new\n").unwrap();
        assert_eq!(
            snapshot_one(temp.path().to_str().unwrap(), 1).errors,
            vec!["candidate_limit_exceeded"]
        );
    }

    #[test]
    fn does_not_walk_nested_repository_markers() {
        let temp = repository();
        let nested = temp.path().join("nested");
        fs::create_dir(&nested).unwrap();
        fs::write(nested.join(".git"), "gitdir: ../.git/modules/nested\n").unwrap();
        fs::write(
            nested.join("secret.md"),
            "not part of the outer repository\n",
        )
        .unwrap();

        let result = snapshot_one(temp.path().to_str().unwrap(), 100);
        assert!(result.errors.is_empty(), "{:?}", result.errors);
        assert!(!result.paths.iter().any(|path| path.starts_with("nested/")));
    }

    #[test]
    fn supports_sha256_git_repositories() {
        let temp = TempDir::new().unwrap();
        let init = Command::new("git")
            .arg("-C")
            .arg(temp.path())
            .args(["init", "-q", "--object-format=sha256", "-b", "main"])
            .output()
            .unwrap();
        assert!(
            init.status.success(),
            "{}",
            String::from_utf8_lossy(&init.stderr)
        );
        git(temp.path(), &["config", "user.name", "Snapshot Test"]);
        git(
            temp.path(),
            &["config", "user.email", "snapshot@example.test"],
        );
        fs::write(temp.path().join("sha256.md"), "sha256\n").unwrap();
        git(temp.path(), &["add", "sha256.md"]);
        git(temp.path(), &["commit", "-qm", "sha256"]);

        let result = snapshot_one(temp.path().to_str().unwrap(), 100);
        assert!(result.errors.is_empty(), "{:?}", result.errors);
        assert_eq!(result.head.as_ref().map(String::len), Some(64));
        assert_eq!(result.paths, vec!["sha256.md"]);
    }

    #[cfg(unix)]
    #[test]
    fn reports_tracked_non_utf8_paths_as_incomplete_coverage() {
        use std::os::unix::ffi::OsStrExt;

        let temp = repository();
        let invalid_name = std::ffi::OsStr::from_bytes(b"invalid-\xff.md");
        fs::write(temp.path().join(invalid_name), "non-UTF-8 path\n").unwrap();
        git(temp.path(), &["add", "--all"]);
        git(temp.path(), &["commit", "-qm", "non-UTF-8 path"]);

        let result = snapshot_one(temp.path().to_str().unwrap(), 100);
        assert_eq!(result.errors, vec!["tracked_path_not_utf8"]);
    }

    #[test]
    fn test_redacts_tokens() {
        assert_eq!(redact("sample: ghp_1234567890123456"), "sample: [REDACTED]");
        assert_eq!(redact("sample: GHP_1234567890123456"), "sample: [REDACTED]");
        assert_eq!(
            redact("pat: github_pat_1234567890123456"),
            "pat: [REDACTED]"
        );
        assert_eq!(redact("key: sk-1234567890123456"), "key: [REDACTED]");
        assert_eq!(redact("too_short: ghp_12345"), "too_short: ghp_12345");
    }

    #[test]
    fn test_redacts_url_credentials() {
        assert_eq!(
            redact("clone: https://user:pass@github.com/repo.git"),
            "clone: https://[REDACTED]@github.com/repo.git"
        );
        assert_eq!(
            redact("regular: https://github.com/repo.git"),
            "regular: https://github.com/repo.git"
        );
    }

    #[test]
    fn test_redacts_bearer_tokens() {
        assert_eq!(
            redact("Authorization: Bearer my-secret-token-123456"),
            "Authorization: Bearer [REDACTED]"
        );
        assert_eq!(redact("bearer token_1234567890_extra"), "bearer [REDACTED]");
    }

    #[test]
    fn test_redacts_secret_assignments() {
        let input =
            "name = \"test\"\npassword: test_password_secret\napi_key = test_secret_key_123\nnormal_line = true";
        let expected =
            "name = \"test\"\npassword: [REDACTED]\napi_key = [REDACTED]\nnormal_line = true";
        assert_eq!(redact(input), expected);
    }

    #[test]
    fn test_redacts_private_keys() {
        let input = concat!(
            "prefix\n",
            "-----BEGIN ",
            "RSA PRIVATE KEY-----\n",
            "MIIEogIBAAKCAQEA0...\n",
            "-----END ",
            "RSA PRIVATE KEY-----\n",
            "suffix"
        );
        assert_eq!(redact(input), "prefix\n[REDACTED PRIVATE KEY]\nsuffix");
    }

    #[test]
    fn test_preserves_unicode_and_clean_text() {
        let clean = "Zażółć gęślą jaźń 🚀 123 456\nStandard text with nothing sensitive.";
        assert_eq!(redact(clean), clean);
    }
}
