//! Native subtitle pagination; offsets are Unicode code points, not bytes.
#![forbid(unsafe_code)]

use regex::Regex;
use serde_json::{Value, json};
use std::sync::LazyLock;

static ATOMS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?s)[々〆〇ヶ一-龯]+\[[^\[\]]+\]|.").expect("constant regex"));

pub fn subtitle_pages(source: String, limit: i64) -> Result<Vec<Value>, String> {
    let atoms: Vec<_> = ATOMS
        .find_iter(&source)
        .map(|m| {
            let raw = m.as_str();
            let plain = if raw.chars().count() > 1 {
                raw.split_once('[').map_or(raw, |(base, _)| base)
            } else {
                raw
            };
            (raw, plain.chars().count() as i64, plain.chars().last())
        })
        .collect();
    let mut total: i64 = atoms.iter().map(|a| a.1).sum();
    let minimum = 3.max(limit.div_euclid(4));
    let (mut cursor, mut offset) = (0, 0);
    let mut pages = Vec::new();
    while cursor < atoms.len() {
        let (mut count, mut best, mut score, mut punctuation_cut) =
            (0, cursor + 1, f64::NEG_INFINITY, false);
        for (i, &(_, size, ending)) in atoms.iter().enumerate().skip(cursor) {
            count += size;
            if count > limit {
                break;
            }
            let comma = matches!(ending, Some('、' | '，' | ','));
            if (matches!(ending, Some('。' | '！' | '？' | '!' | '?')) && i < atoms.len() - 1)
                || (comma && count >= 8 && total - count >= 5)
            {
                best = i + 1;
                punctuation_cut = true;
                break;
            }
            let remaining = total - count;
            if remaining > 0 && remaining < minimum {
                continue;
            }
            let semantic = if comma {
                8.0
            } else if ending.is_some_and(|c| "はがをにでとへもねよ".contains(c)) {
                3.0
            } else {
                0.0
            };
            let value =
                semantic - (count as f64 - (limit as f64).min(total as f64 / 2.0)).abs() * 0.4;
            if count as f64 >= (minimum as f64).min(limit as f64 / 2.0) && value > score {
                score = value;
                best = i + 1;
            }
        }
        let stop = if punctuation_cut || total > limit {
            best
        } else {
            atoms.len()
        };
        let part: String = atoms[cursor..stop].iter().map(|a| a.0).collect();
        let length: i64 = atoms[cursor..stop].iter().map(|a| a.1).sum();
        pages.push(json!({"japanese":part,"char_start":offset,"char_end":offset+length}));
        cursor = stop;
        offset += length;
        total -= length;
    }
    if pages.is_empty() {
        pages.push(json!({"japanese":source,"char_start":0,"char_end":0}));
    }
    Ok(pages)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ruby_and_unicode_offsets() {
        assert_eq!(
            subtitle_pages("今日[きょう]。😀".into(), 21).unwrap(),
            vec![
                json!({"japanese":"今日[きょう]。","char_start":0,"char_end":3}),
                json!({"japanese":"😀","char_start":3,"char_end":4})
            ]
        );
    }
    #[test]
    fn empty_and_nonpositive_limit() {
        assert_eq!(
            subtitle_pages("".into(), 0).unwrap(),
            vec![json!({"japanese":"","char_start":0,"char_end":0})]
        );
        assert_eq!(
            subtitle_pages("日本[にほん]語".into(), -1).unwrap().len(),
            2
        );
    }
}
