"use client";

import { useState } from "react";
import { ChatListProvider } from "@/lib/chat-list";
import { Sidebar } from "./Sidebar";
import styles from "./AppShell.module.css";

/** 왼쪽 메뉴바(기본 닫힘) + 본문. 닫혀 있을 때도 왼쪽에 메인 색 띠를 두고, 경계선 위의 메뉴 버튼(☰)으로 열고 닫는다 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);

  const toggle = () => setOpen((value) => !value);

  return (
    <ChatListProvider>
      <div className={open ? `${styles.shell} ${styles.open}` : styles.shell}>
        <aside id="sidebar" className={styles.sidebar} aria-label="메뉴" hidden={!open}>
          <Sidebar
            onNavigate={() => window.matchMedia?.("(max-width: 768px)").matches && setOpen(false)}
          />
        </aside>
        {open && <div className={styles.backdrop} onClick={toggle} aria-hidden="true" />}
        <button
          type="button"
          className={styles.toggle}
          onClick={toggle}
          aria-controls="sidebar"
          aria-expanded={open}
          aria-label={open ? "메뉴 닫기" : "메뉴 열기"}
        >
          <span aria-hidden="true" className={styles.bars}>
            <span />
            <span />
            <span />
          </span>
        </button>
        <main className={styles.main}>{children}</main>
      </div>
    </ChatListProvider>
  );
}
