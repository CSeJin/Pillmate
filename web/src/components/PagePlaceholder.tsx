import styles from "./PagePlaceholder.module.css";

/** #168~#172에서 채울 빈 화면 */
export function PagePlaceholder({
  title,
  issue,
  children,
}: {
  title: string;
  issue: string;
  children?: React.ReactNode;
}) {
  return (
    <section className={styles.page}>
      <h1>{title}</h1>
      <p className={styles.note}>{children ?? `${issue}에서 화면을 만듭니다.`}</p>
    </section>
  );
}
