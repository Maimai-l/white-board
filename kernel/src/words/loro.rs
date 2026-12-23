//! 用 Loro 合文字。

use std::sync::Arc;

use loro::{ExpandType, ExportMode, LoroDoc, LoroText, StyleConfig, StyleConfigMap, TextDelta};

use super::{joined, Peer, BOLD};

pub struct Doc {
    doc: LoroDoc,
    text: LoroText,
}

impl Doc {
    pub fn new(peer: Peer) -> Option<Doc> {
        let doc = LoroDoc::new();
        let mut styles = StyleConfigMap::new();
        // 紧挨着粗体打的字不自动跟着变粗：粗不粗由打字的那台说了算
        styles.insert(BOLD.into(), StyleConfig { expand: ExpandType::None });
        doc.config_text_style(styles);
        doc.set_peer_id(peer.number(64)).ok()?;
        let text = doc.get_text("t");
        Some(Doc { doc, text })
    }

    pub fn load(blob: &[u8], peer: Peer) -> Option<Doc> {
        let doc = Doc::new(peer)?;
        doc.import(blob)?;
        Some(doc)
    }

    pub fn import(&self, blob: &[u8]) -> Option<()> {
        self.doc.import(blob).ok().map(|_| ())
    }

    pub fn insert(&self, at: usize, words: &str) -> Option<()> {
        self.text.insert_utf16(at, words).ok()
    }

    pub fn remove(&self, at: usize, length: usize) -> Option<()> {
        self.text.delete_utf16(at, length).ok()
    }

    pub fn bold(&self, at: usize, length: usize, on: bool) -> Option<()> {
        let range = at..at + length;
        if on { self.text.mark_utf16(range, BOLD, true) } else { self.text.unmark_utf16(range, BOLD) }.ok()
    }

    pub fn read(&self) -> (Arc<str>, Arc<[u32]>) {
        joined(self.text.to_delta().into_iter().filter_map(|part| match part {
            TextDelta::Insert { insert, attributes } => {
                let bold = attributes.is_some_and(|all| all.get(BOLD).is_some_and(|value| *value == true.into()));
                Some((insert, bold))
            }
            _ => None,
        }))
    }

    pub fn export(&self) -> Option<Vec<u8>> {
        self.doc.commit();
        self.doc.export(ExportMode::all_updates()).ok()
    }
}
