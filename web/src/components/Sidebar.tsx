"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { useChatList } from "@/lib/chat-list";
import { NAV_ITEMS } from "@/lib/nav";
import styles from "./Sidebar.module.css";

function Avatar() {
  return (
    <svg className={styles.avatar} viewBox="0 0 64 64" aria-hidden="true">
      <circle
        cx="32"
        cy="32"
        r="31"
        fill="var(--color-bg)"
        stroke="var(--color-border)"
        strokeWidth="2"
      />
      <circle cx="32" cy="25" r="10" fill="none" stroke="var(--color-primary)" strokeWidth="3" />
      <path
        d="M14 52c3-9 10-13 18-13s15 4 18 13"
        fill="none"
        stroke="var(--color-primary)"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { status, member, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [chatOpen, setChatOpen] = useState(true);
  const { chats, activeId } = useChatList();
  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);

  async function onLogout() {
    await logout();
    router.replace("/login");
  }

  const [chat, ...rest] = NAV_ITEMS;
  return (
    <div className={styles.panel}>
      <Link href="/" className={styles.brand} onClick={onNavigate} aria-label="Pillmate 처음 화면">
        {/* eslint-disable-next-line @next/next/no-img-element -- 작은 로고는 원본 그대로 */}
        <img src="/brand/wordmark.png" alt="" width={140} height={21} decoding="async" />
      </Link>

      <div className={styles.account}>
        <Avatar />
        {status === "authenticated" ? (
          <>
            <span className={styles.email}>{member.email}</span>
            <button type="button" className={styles.textButton} onClick={onLogout}>
              로그아웃
            </button>
          </>
        ) : (
          <Link href="/login" className={styles.login} onClick={onNavigate}>
            로그인 · 회원가입
          </Link>
        )}
      </div>

      <nav aria-label="주 메뉴" className={styles.nav}>
        <div className={styles.group}>
          <div className={styles.row}>
            <Link
              href={chat.href}
              className={isActive(chat.href) ? `${styles.link} ${styles.active}` : styles.link}
              aria-current={isActive(chat.href) ? "page" : undefined}
              onClick={onNavigate}
            >
              {chat.label}
            </Link>
            <button
              type="button"
              className={styles.caret}
              aria-expanded={chatOpen}
              aria-controls="chat-history"
              aria-label={chatOpen ? "상담 목록 접기" : "상담 목록 펼치기"}
              onClick={() => setChatOpen((v) => !v)}
            >
              <span aria-hidden="true">{chatOpen ? "▾" : "▸"}</span>
            </button>
          </div>
          {chatOpen && (
            <div id="chat-history" className={styles.history}>
              <Link href="/chat" className={styles.newChat} onClick={onNavigate}>
                + 새 상담
              </Link>
              {status === "authenticated" && chats.length > 0 && (
                <ul className={styles.chats} aria-label="지난 상담">
                  {chats.map((c) => {
                    const current = pathname === "/chat" && c.id === activeId;
                    return (
                      <li key={c.id}>
                        <Link
                          href={`/chat?id=${encodeURIComponent(c.id)}`}
                          className={
                            current ? `${styles.chatItem} ${styles.chatActive}` : styles.chatItem
                          }
                          aria-current={current ? "true" : undefined}
                          title={c.title}
                          onClick={onNavigate}
                        >
                          {c.title}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </div>
        {rest.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className={isActive(item.href) ? `${styles.link} ${styles.active}` : styles.link}
            aria-current={isActive(item.href) ? "page" : undefined}
            onClick={onNavigate}
          >
            {item.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
