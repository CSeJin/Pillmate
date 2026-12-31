import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { REVIEW_BADGE } from "@/lib/reply";
import { BAN, EMERGENCY, HIGH, MODERATE, RECOMMENDATION, UNKNOWN, ds, reply } from "./fixtures";
import { ReplyCards } from "./ReplyCards";

const card = (name: string) => screen.getByRole("article", { name });

describe("약 확인 판정 카드", () => {
  it("데모: 70대 + 와파린 + 이부프로펜 → 높음, 근거·환자군·출처·대신 이렇게 하세요가 모두 보인다", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: HIGH }) })} />);
    const c = card("약 확인 결과");
    expect(within(c).getByText("위험도 높음")).toBeVisible();
    expect(within(c).getByText(HIGH.verdict!)).toBeVisible();
    const reasons = within(c).getByRole("region", { name: "판단 근거" });
    expect(within(reasons).getByText("병용 주의·높음")).toBeVisible();
    expect(within(reasons).getByText(HIGH.findings[0].message)).toBeVisible();
    expect(within(reasons).getByText("노인")).toBeVisible();
    expect(within(reasons).getByText(HIGH.restriction_lines![0].text)).toBeVisible();
    expect(within(c).getByRole("region", { name: "대신 이렇게 하세요" })).toHaveTextContent(
      HIGH.advice![0],
    );
    const sources = within(c).getByRole("region", { name: "출처" });
    expect(
      within(sources).getByRole("link", { name: HIGH.cited_products[0].name }),
    ).toHaveAttribute("href", expect.stringContaining("itemSeq=198700001"));
    expect(screen.getByRole("link", { name: "그래프로 보기" })).toHaveAttribute(
      "href",
      "/graph?ids=198700001%2C197700120&names=%EC%99%80%ED%8C%8C%EB%A6%B0%2C%EC%9D%B4%EB%B6%80%ED%94%84%EB%A1%9C%ED%8E%9C",
    );
  });

  it("계열 경고·검수 전 근거 배지: medium·low만, reviewed는 배지 없음", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: HIGH }) })} />);
    const items = within(screen.getByRole("region", { name: "판단 근거" })).getAllByRole(
      "listitem",
    );
    expect(within(items[0]).queryByText(REVIEW_BADGE)).toBeNull();
    expect(within(items[1]).getByText(REVIEW_BADGE)).toBeVisible();
    expect(within(items[1]).getByText("계열 경고")).toBeVisible();
  });

  it("금기: 환자군 금지와 대신 이렇게 하세요", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: BAN }) })} />);
    const c = card("약 확인 결과");
    expect(within(c).getByText("위험도 금기")).toBeVisible();
    expect(within(c).getByText("소아")).toBeVisible();
    expect(within(c).getByText(BAN.restriction_lines![0].text)).toBeVisible();
    expect(within(c).getByText(BAN.advice![0])).toBeVisible();
  });

  it("짧게 줄인 DUR 사유는 '원문'을 접어서 함께 (#173)", () => {
    const full =
      "임부에 대한 안전성 미확립. 임신 말기에 투여시 태아의 동맥관조기폐쇄 가능성. 임신 약 20주 이후 …";
    const data = {
      ...BAN,
      restrictions: [
        {
          group: "임부",
          code: "PREGNANT",
          level: "ban" as const,
          applies: true,
          ingredient: "이부프로펜",
          message: "임부에 대한 안전성 미확립.",
          source: "식약처 DUR",
          message_full: full,
        },
      ],
    };
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: data }) })} />);
    expect(screen.getByText("DUR 사유 원문")).toBeVisible();
    expect(screen.getByText(`이부프로펜: ${full}`)).toBeInTheDocument();
  });

  it("보통: '해당되면' 참고가 접히지 않고 보인다", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: MODERATE }) })} />);
    expect(screen.getByText("위험도 보통")).toBeVisible();
    const ref = screen.getByRole("region", { name: "참고 (해당되는 경우)" });
    expect(ref).toHaveTextContent("65세 이상이라면");
    expect(ref).toHaveTextContent(MODERATE.conditional_lines![0].text);
  });

  it("확인 불가: 그래프 미연결 안내가 판단 근거에", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ drug_check: UNKNOWN }) })} />);
    expect(screen.getByText("위험도 확인 불가")).toBeVisible();
    expect(screen.getByRole("region", { name: "판단 근거" })).toHaveTextContent(UNKNOWN.notes![0]);
  });

  it("verdict가 없는 이전 기록은 content 첫 줄에서 판정 문장을 쓴다", () => {
    const old = { ...HIGH, verdict: undefined };
    render(
      <ReplyCards
        reply={reply({
          content:
            "**와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다.** (위험도: 높음)\n\n…",
          data_sources: ds({ drug_check: old }),
        })}
      />,
    );
    expect(
      screen.getByText("와파린과 이부프로펜을 함께 복용하면 출혈 위험이 커질 수 있습니다."),
    ).toBeVisible();
  });
});

describe("증상 추천 카드", () => {
  it("1순위·다른 후보, 확인 못 한 슬롯 안내, 1순위 주의 안내, 한계 안내", () => {
    render(<ReplyCards reply={reply({ data_sources: ds({ recommendation: RECOMMENDATION }) })} />);
    const c = card("증상 추천 결과");
    expect(within(c).getByRole("list", { name: "안내" })).toHaveTextContent(
      "알레르기를 확인하지 못한 채",
    );
    const top = within(c).getByRole("region", { name: "1순위 후보" });
    expect(
      within(top).getByRole("link", { name: RECOMMENDATION.candidates[0].name }),
    ).toBeVisible();
    expect(within(top).getByText("드시는 약과 병용 주의")).toBeVisible();
    expect(within(top).getByText(RECOMMENDATION.candidates[0].caution_notice![0])).toBeVisible();
    expect(within(top).getByText("복용법")).toBeVisible(); // 접힌 제목
    const others = within(c).getByRole("region", { name: "다른 후보" });
    expect(within(others).getByText(/물어보신 약과 성분 겹침\(게보린\)/)).toBeVisible();
    expect(within(c).getByRole("note")).toHaveTextContent(RECOMMENDATION.limit_notice!);
  });

  it("후보 없음은 서버 문장을 그대로", () => {
    const none = {
      ...RECOMMENDATION,
      status: "no_candidate" as const,
      candidates: [],
      limit_notice: null,
    };
    render(
      <ReplyCards
        reply={reply({
          content: "지금 정보로는 안전하게 추천드릴 만한 일반의약품을 찾기 어려워요.",
          data_sources: ds({ recommendation: none }),
        })}
      />,
    );
    expect(screen.getByText(/추천드릴 만한 일반의약품을 찾기 어려워요/)).toBeVisible();
  });
});

describe("응급", () => {
  it("응급 카드가 맨 위에 있고 추천 카드는 그리지 않는다", () => {
    const blocked = { ...RECOMMENDATION, status: "emergency" as const };
    render(
      <ReplyCards
        reply={reply({ data_sources: ds({ emergency: EMERGENCY, recommendation: blocked }) })}
      />,
    );
    const alert = screen.getByRole("alert", { name: "응급 안내" });
    expect(alert).toHaveTextContent("즉시 119");
    expect(within(alert).getByRole("region", { name: "지금 하실 일" })).toHaveTextContent(
      EMERGENCY.actions[0],
    );
    expect(screen.queryByRole("article", { name: "증상 추천 결과" })).toBeNull();
  });
});

describe("구조화 필드가 없을 때", () => {
  it("content(마크다운)를 굵게·목록만 해석해 보여 준다", () => {
    render(
      <ReplyCards
        reply={reply({ content: "**안녕하세요.** 증상을 알려 주세요.\n\n- 두통\n- 기침" })}
      />,
    );
    expect(screen.getByText("안녕하세요.").tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["두통", "기침"]);
    expect(screen.queryByRole("article")).toBeNull();
  });
});
