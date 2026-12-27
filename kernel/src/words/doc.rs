//! 用 yrs（Yjs 的 Rust 版）合文字。

use std::sync::Arc;

use yrs::types::text::YChange;
use yrs::types::Attrs;
use yrs::updates::decoder::Decode;
use yrs::{Any, ClientID, OffsetKind, Options, Out, ReadTxn, StateVector, Text, TextRef, Transact, Update};

use super::{joined, Peer, BOLD};

pub struct Doc {
    doc: yrs::Doc,
    text: TextRef,
}

impl Doc {
    pub fn new(peer: Peer) -> Option<Doc> {
        // 号只有 53 位
        let mut options = Options::with_client_id(ClientID::new(peer.number(53)));
        options.offset_kind = OffsetKind::Utf16;
        // 默认收到「删掉一个粗体字」时会顺手清掉空了的粗体标记。清没清看各段到达的先后，又不告诉别人，
        // 两台的粗体就不一样了
        options.cleanup_formatting = false;
        let doc = yrs::Doc::with_options(options);
        let text = doc.get_or_insert_text("t");
        Some(Doc { doc, text })
    }

    pub fn load(blob: &[u8], peer: Peer) -> Option<Doc> {
        let doc = Doc::new(peer)?;
        doc.import(blob)?;
        Some(doc)
    }

    pub fn import(&self, blob: &[u8]) -> Option<()> {
        self.doc.transact_mut().apply_update(Update::decode_v1(blob).ok()?).ok()
    }

    pub fn insert(&self, at: usize, words: &str) -> Option<()> {
        self.text.insert(&mut self.doc.transact_mut(), at as u32, words);
        Some(())
    }

    pub fn remove(&self, at: usize, length: usize) -> Option<()> {
        self.text.remove_range(&mut self.doc.transact_mut(), at as u32, length as u32);
        Some(())
    }

    pub fn bold(&self, at: usize, length: usize, on: bool) -> Option<()> {
        let value = if on { Any::Bool(true) } else { Any::Null };
        let bold = Attrs::from([(BOLD.into(), value)]);
        self.text.format(&mut self.doc.transact_mut(), at as u32, length as u32, bold);
        Some(())
    }

    pub fn read(&self) -> (Arc<str>, Arc<[u32]>) {
        let parts = self.text.diff(&self.doc.transact(), YChange::identity);
        joined(parts.into_iter().filter_map(|part| match part.insert {
            Out::Any(Any::String(words)) => {
                let bold = part.attributes.is_some_and(|all| all.get(BOLD) == Some(&Any::Bool(true)));
                Some((words.to_string(), bold))
            }
            _ => None,
        }))
    }

    pub fn export(&self) -> Option<Vec<u8>> {
        Some(self.doc.transact().encode_state_as_update_v1(&StateVector::default()))
    }
}
