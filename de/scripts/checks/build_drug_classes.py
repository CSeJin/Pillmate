"""약효 계열 사전 (계열 → ATC 접두어 → 성분, #141).

라벨은 "항응고제(와파린 등)를 투여 중인 환자"처럼 계열로만 적는 경우가 많다. 계열마다
  - 라벨 표현(별칭): 주의사항에 실제로 나오는 말
  - ATC 접두어: WHO ATC 분류. 성분의 ATC = 그 성분만 든 유효 완제품(일반+전문)의 ATC 중 제품 2개 이상이거나 절반 이상인 것 모두
  - 제외 ATC: 접두어 안이지만 계열이 아닌 성분 (M01AX05 글루코사민 등)
  - 직접 적은 성분: ATC로 안 잡히는 성분과 근거
를 두고 성분 목록을 만든다. 라벨 커버리지는 병용 조항(상호작용·복용 금지·상의·기타 주의 중 병용 표현이 있는 항목)
에 나오는 '…제/…약' 표현을 문서 수로 세어, 상위 표현 중 사전 별칭으로 덮이는 비율을 본다.

실행 (de/scripts/checks 에서): PILLMATE_ENV=local python build_drug_classes.py [--upload]
결과: data/drug_classes.json, docs/drug_classes.md
      --upload: silver/drug_classes/<RUN_DATE>/drug_classes.json (라벨 ETL·그래프 적재가 읽음, #191)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
DATA_PATH = ROOT / "data" / "drug_classes.json"
DOC_PATH = ROOT / "docs" / "drug_classes.md"
VERSION = "drug-classes-v1"
ATC_SOURCE = "WHO ATC/DDD Index (https://atcddd.fhi.no/atc_ddd_index/), 성분 ATC는 식약처 허가정보 ATC_CODE"

# 이름, 라벨 별칭, ATC 접두어, 제외 ATC, 직접 적은 성분 [(이름, 근거)], 근거
CLASSES: list[dict] = [
    dict(name="항응고제", aliases=["항응고제", "항응혈제", "혈액응고저지제", "혈액응고억제제", "쿠마린계", "와파린유사약물", "경구용항응고제", "경구항응고제"],
         atc=["B01AA", "B01AB", "B01AE", "B01AF", "B01AX"], basis="B01AA 비타민K 길항제·B01AB 헤파린군·B01AE 트롬빈 직접 억제제·B01AF Xa 직접 억제제"),
    dict(name="항혈소판제", aliases=["항혈소판제", "혈소판응집억제제", "혈소판응집저해제", "혈소판기능억제제", "항혈소판약"],
         atc=["B01AC"], basis="B01AC 혈소판 응집 억제제 (아스피린 B01AC06 포함)"),
    dict(name="혈전용해제", aliases=["혈전용해제", "혈전용해약"], atc=["B01AD"], basis="B01AD 효소"),
    dict(name="항혈전제", aliases=["항혈전제", "항혈전약"], atc=["B01A"], basis="B01A 항혈전제 전체"),
    dict(name="NSAIDs", aliases=["비스테로이드성소염진통제", "비스테로이드소염진통제", "비스테로이드성항염증제", "비스테로이드성소염제",
                                 "비스테로이드소염제", "비스테로이드성진통소염제", "비스테로이드성해열진통제", "소염진통제", "소염진통약", "해열소염진통제", "NSAID", "NSAIDs"],
         atc=["M01A", "N02BA"], exclude=["M01AX05", "M01AX21", "M01AX25", "M01AX26"],
         basis="M01A 비스테로이드 항염·항류마티스제, N02BA 살리실산 유도체. 글루코사민·디아세레인·콘드로이틴·아보카도소야는 제외"),
    dict(name="COX-2 억제제", aliases=["COX-2저해제", "COX-2억제제", "COX2억제제", "선택적COX-2"], atc=["M01AH"], basis="M01AH 콕시브"),
    dict(name="살리실산제제", aliases=["살리실산제제", "살리실산제", "살리실산염", "살리실산계"], atc=["N02BA", "B01AC06"], basis="N02BA 살리실산 유도체, 아스피린 B01AC06"),
    dict(name="부신피질호르몬제", aliases=["부신피질호르몬제", "부신피질스테로이드", "코르티코스테로이드", "글루코코르티코이드", "스테로이드제", "당질코르티코이드", "코르티코스테로이드제", "부신피질호르몬"],
         atc=["H02AB", "H02AA"], basis="H02AB 글루코코르티코이드·H02AA 미네랄코르티코이드 (전신용)"),
    dict(name="SSRI", aliases=["선택적세로토닌재흡수억제제", "선택적세로토닌재흡수저해제", "세로토닌재흡수억제제", "세로토닌재흡수저해제", "SSRI", "SSRIs"], atc=["N06AB"], basis="N06AB 선택적 세로토닌 재흡수 억제제"),
    dict(name="SNRI", aliases=["세로토닌노르에피네프린재흡수억제제", "세로토닌-노르에피네프린재흡수억제제", "SNRI"],
         atc=["N06AX16", "N06AX21", "N06AX23"], basis="벤라팍신 N06AX16·둘록세틴 N06AX21·데스벤라팍신 N06AX23"),
    dict(name="MAO 억제제", aliases=["MAO억제제", "MAO저해제", "모노아민산화효소억제제", "모노아민산화효소저해제", "MAOI"],
         atc=["N06AF", "N06AG", "N04BD"], extra=[("리네졸리드", "가역적 비선택 MAO 억제 작용 (허가정보 경고)")],
         basis="N06AF 비선택 MAO 억제제·N06AG MAO-A 억제제·N04BD MAO-B 억제제"),
    dict(name="삼환계 항우울제", aliases=["삼환계항우울제", "삼환계항우울약", "삼환계"], atc=["N06AA"], basis="N06AA 비선택 모노아민 재흡수 억제제"),
    dict(name="항우울제", aliases=["항우울제", "항우울약"], atc=["N06A"], basis="N06A 항우울제 전체"),
    dict(name="항정신병약", aliases=["항정신병약", "항정신병제", "페노티아진계", "신경이완제"], atc=["N05A"], exclude=["N05AN01"], basis="N05A 항정신병약 (리튬 제외)"),
    dict(name="리튬", aliases=["리튬제제", "리튬"], atc=["N05AN01"], basis="N05AN01 리튬"),
    dict(name="벤조디아제핀계", aliases=["벤조디아제핀계", "벤조디아제핀"], atc=["N05BA", "N05CD", "N03AE"], basis="N05BA·N05CD·N03AE 벤조디아제핀 유도체"),
    dict(name="바르비탈계", aliases=["바르비탈계", "바르비투르산계", "바르비투레이트", "바르비탈산유도체"], atc=["N03AA", "N05CA"], basis="N03AA·N05CA 바르비투르산 유도체"),
    dict(name="수면진정제", aliases=["수면제", "진정제", "최면진정제", "수면진정제", "진정수면제"], atc=["N05C"], basis="N05C 수면제·진정제"),
    dict(name="항불안제", aliases=["항불안제", "신경안정제", "정신안정제"], atc=["N05B"], basis="N05B 항불안제"),
    dict(name="중추신경억제제", aliases=["중추신경억제제", "중추신경계억제제", "중추억제제", "중추신경억제약"],
         atc=["N05A", "N05B", "N05C", "N03A", "N02A"], extra=[("에탄올", "허가정보 표현 '알코올 등 중추신경억제제'")],
         basis="ATC 단일 분류 없음. 항정신병약·항불안제·수면진정제·항전간제·오피오이드를 묶음 (허가정보 '중추신경억제제' 예시 범위)"),
    dict(name="항전간제", aliases=["항전간제", "항경련제", "항간질제", "항뇌전증제"], atc=["N03A"], basis="N03A 항전간제"),
    dict(name="오피오이드", aliases=["마약성진통제", "오피오이드", "아편유사제", "마약성진통약", "마약류진통제"], atc=["N02A", "R05DA"],
         basis="N02A 오피오이드·R05DA 아편 알칼로이드 진해제(코데인 등)"),
    dict(name="항히스타민제", aliases=["항히스타민제", "항히스타민약", "H1수용체차단제", "H1길항제"], atc=["R06A"], basis="R06A 전신용 항히스타민제"),
    dict(name="항콜린제", aliases=["항콜린제", "항콜린약", "항무스카린제", "부교감신경억제제", "부교감신경차단제", "항콜린작용약"],
         atc=["A03AB", "A03BA", "A03BB", "G04BD", "N04A", "R03BB"], basis="A03AB·A03BA·A03BB 진경 항콜린제, G04BD 비뇨기 진경제, N04A 항콜린성 항파킨슨제, R03BB 흡입 항콜린제"),
    dict(name="교감신경흥분제", aliases=["교감신경흥분제", "교감신경흥분약", "교감신경작용제", "교감신경작용약", "승압제", "혈관수축제", "아드레날린작동제", "교감신경자극제", "교감신경약", "교감신경유사약", "교감신경흥분약물"],
         atc=["C01CA", "R01BA", "R03CA", "R03CC", "R01AA", "R01AB"], basis="C01CA 아드레날린·도파민 작용제, R01BA 전신 비충혈제거제, R01AA·R01AB 국소 비충혈제거제, R03CA·R03CC 전신 β 작용제"),
    dict(name="베타차단제", aliases=["베타차단제", "β차단제", "베타수용체차단제", "β-차단제", "베타-차단제", "β수용체차단제", "베타아드레날린수용체차단제"],
         atc=["C07"], basis="C07 베타 차단제"),
    dict(name="칼슘채널차단제", aliases=["칼슘채널차단제", "칼슘길항제", "칼슘통로차단제", "칼슘차단제", "칼슘채널길항제", "칼슘통로길항제"], atc=["C08"], basis="C08 칼슘 채널 차단제"),
    dict(name="ACE 억제제", aliases=["ACE억제제", "ACE저해제", "안지오텐신전환효소억제제", "안지오텐신전환효소저해제", "안지오텐신변환효소억제제"],
         atc=["C09A", "C09B"], basis="C09A·C09B ACE 억제제(복합 포함)"),
    dict(name="안지오텐신 수용체 차단제", aliases=["안지오텐신수용체차단제", "안지오텐신II수용체차단제", "안지오텐신Ⅱ수용체차단제", "안지오텐신수용체길항제", "안지오텐신II수용체길항제", "안지오텐신Ⅱ수용체길항제", "ARB"],
         atc=["C09C", "C09D"], basis="C09C·C09D 안지오텐신 II 수용체 차단제(복합 포함)"),
    dict(name="이뇨제", aliases=["이뇨제", "이뇨약"], atc=["C03"], basis="C03 이뇨제"),
    dict(name="티아지드계 이뇨제", aliases=["티아지드계이뇨제", "치아짓계이뇨제", "티아지드계", "치아지드계", "치아짓계"], atc=["C03AA", "C03BA"], basis="C03AA 티아지드·C03BA 티아지드 유사 설폰아미드"),
    dict(name="루프 이뇨제", aliases=["루프이뇨제", "고리이뇨제"], atc=["C03CA"], basis="C03CA 설폰아미드 루프 이뇨제"),
    dict(name="칼륨보존성 이뇨제", aliases=["칼륨보존성이뇨제", "칼륨보존이뇨제", "칼륨저류성이뇨제", "칼륨보전이뇨제", "칼륨보전성이뇨제", "항알도스테론제", "알도스테론길항제"], atc=["C03DA", "C03DB"], basis="C03DA 알도스테론 길항제·C03DB 기타 칼륨보존제"),
    dict(name="혈압강하제", aliases=["혈압강하제", "항고혈압제", "강압제", "고혈압치료제", "혈압강하약"], atc=["C02", "C03", "C07", "C08", "C09"], basis="C02~C09 순환기계 혈압 관련 분류 전체"),
    dict(name="강심배당체", aliases=["강심배당체", "디기탈리스제제", "디기탈리스", "강심글리코시드", "강심제"], atc=["C01AA"], basis="C01AA 디기탈리스 배당체"),
    dict(name="항부정맥제", aliases=["항부정맥제", "항부정맥약"], atc=["C01B"], basis="C01B 항부정맥제"),
    dict(name="질산염제제", aliases=["질산염제제", "질산염", "니트레이트", "질산제제", "아질산염"], atc=["C01DA"], basis="C01DA 유기 질산염"),
    dict(name="PDE5 억제제", aliases=["PDE5억제제", "포스포디에스테라제5억제제", "PDE-5억제제"],
         atc=["G04BE03", "G04BE04", "G04BE08", "G04BE09", "G04BE10", "G04BE11"], basis="실데나필·바데나필·타다라필·아바나필·우데나필·미로데나필"),
    dict(name="스타틴", aliases=["HMG-CoA환원효소억제제", "HMG-CoA환원효소저해제", "스타틴계", "스타틴제제"], atc=["C10AA"], basis="C10AA HMG CoA 환원효소 억제제"),
    dict(name="담즙산결합수지", aliases=["담즙산결합수지", "음이온교환수지", "이온교환수지"], atc=["C10AC"],
         name_contains=["콜레스티", "콜레세벨람"],
         basis="C10AC 담즙산 결합제 (성분 이름 콜레스티라민·콜레스티폴·콜레세벨람). 허가정보에 해당 성분 없음(2026-12 수집본) → 라벨 문장은 있으나 성분 0"),
    dict(name="혈당강하제", aliases=["혈당강하제", "경구혈당강하제", "당뇨병치료제", "당뇨병약", "항당뇨병약", "혈당강하약", "혈당저하제", "당뇨병용제", "당뇨병용약"], atc=["A10"], basis="A10 당뇨병용 약"),
    dict(name="인슐린", aliases=["인슐린", "인슐린제제"], atc=["A10A"], basis="A10A 인슐린과 유사체"),
    dict(name="설포닐우레아", aliases=["설포닐우레아", "설포닐요소", "술포닐우레아", "설포닐유레아"], atc=["A10BB"], basis="A10BB 설포닐우레아"),
    dict(name="제산제", aliases=["제산제", "제산약"], atc=["A02A"], basis="A02A 제산제"),
    dict(name="H2 차단제", aliases=["H2수용체차단제", "H2수용체길항제", "H2차단제", "H2길항제", "히스타민H2수용체"], atc=["A02BA"], basis="A02BA H2 수용체 길항제"),
    dict(name="프로톤펌프억제제", aliases=["프로톤펌프억제제", "프로톤펌프저해제", "양성자펌프억제제", "PPI"], atc=["A02BC"], basis="A02BC 프로톤 펌프 억제제"),
    dict(name="테트라사이클린계", aliases=["테트라사이클린계", "테트라싸이클린계", "테트라시클린계"], atc=["J01AA"], basis="J01AA 테트라사이클린"),
    dict(name="퀴놀론계", aliases=["퀴놀론계", "뉴퀴놀론계", "플루오로퀴놀론계", "퀴놀론"], atc=["J01MA", "J01MB"], basis="J01MA 플루오로퀴놀론·J01MB 기타 퀴놀론"),
    dict(name="마크로라이드계", aliases=["마크로라이드계", "마크롤라이드계", "마크로라이드"], atc=["J01FA"], basis="J01FA 마크로라이드"),
    dict(name="아졸계 항진균제", aliases=["아졸계항진균제", "아졸계", "이미다졸계항진균제", "트리아졸계항진균제"], atc=["J02AB", "J02AC"], basis="J02AB 이미다졸·J02AC 트리아졸 (전신용)"),
    dict(name="항생제", aliases=["항생제", "항생물질", "항균제", "경구용항생물질", "항생물질제제"], atc=["J01"], basis="J01 전신용 항균제"),
    dict(name="면역억제제", aliases=["면역억제제", "면역억제약"], atc=["L04A"], basis="L04A 면역억제제"),
    dict(name="경구피임약", aliases=["경구피임약", "경구용피임약", "피임약", "경구피임제", "피임제", "호르몬피임제"], atc=["G03A"], basis="G03A 전신용 호르몬 피임제"),
    dict(name="에스트로겐", aliases=["에스트로겐", "여성호르몬제", "난포호르몬"], atc=["G03C", "G03F"], basis="G03C 에스트로겐·G03F 프로게스토겐·에스트로겐 복합"),
    dict(name="갑상선호르몬", aliases=["갑상선호르몬제", "갑상선호르몬", "갑상선제"], atc=["H03AA"], basis="H03AA 갑상선 호르몬"),
    dict(name="철분제", aliases=["철분제", "철제", "철분제제", "철제제"], atc=["B03A"], basis="B03A 철 제제"),
    dict(name="근이완제", aliases=["근이완제", "골격근이완제", "근육이완제"], atc=["M03"], basis="M03 근이완제"),
    dict(name="항암제", aliases=["항암제", "항종양제", "항악성종양제", "세포독성"], atc=["L01"], basis="L01 항종양제"),
    dict(name="진통제", aliases=["진통제", "해열진통제", "진통약", "해열제"], atc=["N02", "M01A"], exclude=["M01AX05", "M01AX21", "M01AX25", "M01AX26"],
         basis="N02 진통제·M01A 비스테로이드 항염제 (라벨 '다른 진통제·해열제' 범위)"),
    dict(name="항진균제", aliases=["항진균제", "항진균약"], atc=["J02A", "D01B"], basis="J02A 전신용 항진균제·D01B 전신용 피부 항진균제"),
    dict(name="항바이러스제", aliases=["항바이러스제", "항바이러스제제", "항바이러스약"], atc=["J05A"], basis="J05A 직접 작용 항바이러스제"),
    dict(name="HIV 프로테아제 억제제", aliases=["프로테아제억제제", "프로테아제저해제", "HIV프로테아제억제제", "HIV프로테아제저해제"], atc=["J05AE", "J05AR"],
         basis="J05AE 프로테아제 억제제·J05AR HIV 복합제"),
    dict(name="조영제", aliases=["조영제", "요오드조영제", "요오드화조영제", "조영물질"], atc=["V08"], basis="V08 조영제"),
    dict(name="마취제", aliases=["마취제", "마취약", "국소마취제"], atc=["N01"], basis="N01 마취제"),
    dict(name="전신마취제", aliases=["전신마취제", "흡입마취제"], atc=["N01A"], basis="N01A 전신 마취제"),
    dict(name="신경근육차단제", aliases=["신경근육차단제", "신경근차단제", "근이완마취보조제"], atc=["M03A"], basis="M03A 말초 작용 근이완제"),
    dict(name="알파차단제", aliases=["알파차단제", "α차단제", "알파수용체차단제", "α-차단제", "알파-차단제", "α1차단제", "알파아드레날린수용체차단제"],
         atc=["C02CA", "G04CA"], basis="C02CA 알파 차단제(고혈압)·G04CA 알파 차단제(전립선)"),
    dict(name="혈관확장제", aliases=["혈관확장제", "혈관확장약"], atc=["C01D", "C04A", "C02DB", "C02DD"], basis="C01D 심장 혈관확장제·C04A 말초 혈관확장제·C02DB·C02DD"),
    dict(name="항파킨슨제", aliases=["항파킨슨제", "항파킨슨약", "파킨슨병치료제"], atc=["N04"], basis="N04 항파킨슨제"),
    dict(name="감정조절제", aliases=["감정조절제", "기분안정제", "기분조절제"], atc=["N05AN01", "N03AG01", "N03AF01", "N03AX09"],
         basis="리튬 N05AN01·발프로산 N03AG01·카르바마제핀 N03AF01·라모트리진 N03AX09 (ATC 단일 분류 없음, 기분안정제로 쓰는 성분)"),
    dict(name="콜린에스테라제 억제제", aliases=["아세틸콜린에스테라제억제제", "아세틸콜린에스테라제저해제", "콜린에스테라제억제제", "콜린에스테라제저해제", "콜린분해효소억제제"],
         atc=["N06DA", "N07AA"], basis="N06DA 항콜린에스테라제(치매)·N07AA 부교감신경작용 항콜린에스테라제"),
    dict(name="키나아제 억제제", aliases=["키나아제억제제", "키나아제저해제", "키나제억제제", "키나제저해제", "티로신키나아제억제제", "티로신키나제억제제"],
         atc=["L01E", "L01XE"], basis="L01E 단백질 키나아제 억제제 (옛 L01XE)"),
    dict(name="알파글루코시다제 억제제", aliases=["알파글루코시다제억제제", "알파-글루코시다제억제제", "α-글루코시다제억제제", "글루코시다제억제제", "글루코시다제저해제"],
         atc=["A10BF"], basis="A10BF 알파 글루코시다제 억제제"),
    dict(name="SGLT2 억제제", aliases=["SGLT2억제제", "SGLT2저해제", "SGLT-2억제제", "SGLT-2저해제", "나트륨-포도당공동수송체2억제제"],
         atc=["A10BK"], basis="A10BK SGLT2 억제제"),
    dict(name="인슐린분비촉진제", aliases=["인슐린분비촉진제", "인슐린분비촉진약"], atc=["A10BB", "A10BX02", "A10BX03", "A10BX08"],
         basis="A10BB 설포닐우레아·레파글리니드 A10BX02·나테글리니드 A10BX03·미티글리니드 A10BX08"),
    dict(name="칼륨제제", aliases=["칼륨보충제", "칼륨보급제", "칼륨함유제제", "칼륨제제", "칼륨염", "칼륨함유염대용제", "소금대용제", "염대용제", "염분대용제", "칼륨보조제"],
         name_contains=["염화칼륨", "구연산칼륨", "글루콘산칼륨"],
         atc=["A12BA"], basis="A12BA 칼륨"),
    dict(name="칼슘제제", aliases=["칼슘보충제", "칼슘보급제", "칼슘제제", "칼슘함유제제", "칼슘제"], atc=["A12AA"], basis="A12AA 칼슘"),
    dict(name="완하제", aliases=["완하제", "변비약", "하제", "사하제"], atc=["A06A"], basis="A06A 변비약"),
    dict(name="감초 함유 제제", aliases=["감초함유제제", "감초제제", "글리시리진제제", "글리시리진산"], atc=[], name_contains=["감초", "글리시리진"],
         basis="ATC 분류 없음. 성분 이름에 감초·글리시리진이 든 성분 (위알도스테론증·저칼륨혈증 경고의 대상)"),
]

# 계열 경유 판정(#143)에 쓰지 않는 넓은 계열: 성분이 많고 계열 안에서 상호작용이 갈려, 계열 경고를 모든 소속 성분에 옮기면
# 오탐이 많다 (#142 새 쌍: 항생제 48,316·항암제 18,511·혈압강하제 9,005). 좁은 하위 계열(테트라사이클린계·SSRI 등)은 씀
JUDGE_OFF = {"항생제", "항암제", "진통제", "혈압강하제", "항혈전제", "항바이러스제", "항진균제", "마취제", "조영제",
             "혈관확장제", "키나아제 억제제", "근이완제", "항우울제"}

TOKEN_RE = re.compile(r"[가-힣A-Za-z0-9α-ωΑ-ΩⅠ-Ⅻ\-]+")
TERM_RE = re.compile(r"(?:[A-Za-z0-9α-ωΑ-Ω]+-?)?[가-힣]{2,12}(?:제|약)")   # etl unlinked 모양 + 'β-차단제'·'H2차단제' (낱말 전체)
# 앞말 없이는 계열이 아닌 끝말: 앞 낱말과 이어서 하나의 표현으로 ('CYP3A4 억제제', 'HIV 프로테아제 억제제')
BARE = {"억제제", "저해제", "길항제", "유도제", "차단제", "촉진제", "효능약", "작용제", "작용약", "보충제", "보급제", "보조제",
        "이완제", "대용제", "흥분제", "억제약", "차단약", "길항약", "흥분약", "분비촉진제", "환원효소억제제", "효소저해제", "효소억제제"}
# 이 낱말이 앞에 있으면 더 앞까지 잇는다 ('선택적 세로토닌 재흡수 억제제')
CONNECT = {"재흡수", "수용체", "환원효소", "전환효소", "변환효소", "펌프", "채널", "통로", "효소", "분해효소", "세로토닌",
           "노르에피네프린", "인슐린", "분비", "칼륨", "칼슘", "신경", "교감신경", "부교감신경", "소금", "염"}
MAX_TOKENS = 5
ASCII_RE = re.compile(r"[A-Za-z0-9α-ωΑ-ΩⅠ-Ⅻ][A-Za-z0-9α-ωΑ-ΩⅠ-Ⅻ\-]*")     # 'CYP3A4'·'II'·'H2' (단독 '-'는 아님)
STOP_TERMS = {"제제", "정제", "주사제", "복합제", "단일제", "외용제", "내복제", "약제", "해당약", "치료제", "병용약", "치료약",
              "다른약", "의약", "시판약", "이약", "혼합제", "첩부제", "좌제", "산제", "과립제", "시럽제", "점안제", "연고제",
              "현탁제", "액제", "캡슐제", "서방제", "조제", "병용제", "투여약", "경구제", "생약", "한약", "다른제", "상기약",
              "같은약", "이들약", "모든약", "일반약", "전문약", "처방약", "복용약", "동일제", "본제", "이제", "그제",
              "함유제제", "한약제제", "생약제제", "호흡억제", "골수억제", "근육허약", "중추억제", "의약품제", "기타약",
              "트랜스아미나제", "아미노트랜스퍼라제"}
# 약효 계열이 아니라 대사 효소·수송체 기준 표현 (ATC로 성분을 정할 수 없음)
NONCLASS_RE = re.compile(r"CYP|P-?gp|당단백|glycoprotein|UGT|글루쿠로노실|OATP|BCRP|수송체|MATE|\bOCT", re.I)


JOSA = ("과의", "와의", "과는", "와는", "으로", "이나", "과", "와", "을", "를", "은", "는", "이", "가", "의", "에", "로", "나", "도", "만")


def base(w: str) -> str:
    """'소염제와' → '소염제' (조사를 뗀 말이 '…제/…약'일 때만)"""
    if TERM_RE.fullmatch(w):
        return w
    for j in JOSA:
        if w.endswith(j) and TERM_RE.fullmatch(w[: -len(j)]):
            return w[: -len(j)]
    return w


def label_phrases(text: str, keys: list[tuple[str, str]] | None = None) -> set[str]:
    """항목 → '…제/…약' 표현. 끝말(억제제 등)·'…성/계/용' 앞말·효소명은 앞 낱말과 이어 하나로.
    앞으로 더 이은 표현 중 계열에 맞는 가장 짧은 것이 있으면 그것('안지오텐신 II 수용체 길항제'), 없으면 기본 규칙대로"""
    keys = keys if keys is not None else alias_keys(CLASSES)
    toks = list(TOKEN_RE.finditer(text))
    out = set()
    for i, m in enumerate(toks):
        w = base(m.group(0))
        if not TERM_RE.fullmatch(w) or w in STOP_TERMS:
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if nxt and base(nxt.group(0)) in BARE and not text[m.end():nxt.start()].strip():
            continue                                    # 'HIV 프로테아제 억제제'의 '프로테아제'는 따로 세지 않음
        chain = [w]                                     # 공백으로만 이어진 앞 낱말 (최대 MAX_TOKENS)
        j = i - 1
        while j >= 0 and len(chain) < MAX_TOKENS and not text[toks[j].end():toks[j + 1].start()].strip() \
                and re.search(r"[가-힣A-Za-z0-9]", toks[j].group(0)):
            chain.insert(0, toks[j].group(0))
            j -= 1
        n = 1                                           # 기본 규칙으로 잇는 길이
        while n < len(chain):
            prev, head = chain[-n - 1], chain[-n]
            if (n == 1 and w in BARE) or prev in CONNECT or prev.endswith(("성", "계", "용")) or ASCII_RE.fullmatch(prev) \
                    or (prev.endswith("제") and head in BARE):
                n += 1
                continue
            break
        mapped = next((k for k in range(n, len(chain) + 1) if class_of(" ".join(chain[-k:]), keys)), None)
        if mapped:
            n = mapped
        if n == 1 and w in BARE:
            continue                                    # 앞말 없이 끝말만 (문장 첫머리)
        out.add(" ".join(chain[-n:]))
    return out


def squash(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def alias_keys(classes: list[dict]) -> list[tuple[str, str]]:
    """(공백 지운 별칭, 계열 이름), 긴 별칭 먼저"""
    keys = [(squash(a).lower(), c["name"]) for c in classes for a in c["aliases"]]
    return sorted(keys, key=lambda x: -len(x[0]))


def class_of(term: str, keys: list[tuple[str, str]]) -> str:
    """라벨 표현 → 계열 이름. 표현이 별칭으로 끝나면 그 계열 ('경구용항응고제' → 항응고제)"""
    t = squash(term).lower()
    for k, name in keys:
        if t == k or t.endswith(k):
            return name
    return ""


HERBAL_RE = re.compile(r"엑스|추출물|탕$|탕\s")      # 생약 처방 엑스는 약효 계열 성분으로 보지 않음 (작약감초탕 엑스 → M03)
ISOTOPE_RE = re.compile(r"\(\d{1,3}\s*[A-Z][A-Za-z]?\)")   # 방사성의약품 '염화칼륨(201TI)'은 칼륨 보충이 아님


def first_atc(raw: str) -> str:
    return (raw or "").split(",")[0].strip().upper()


def ingredient_atc(g, names: dict[str, str] | None = None) -> dict[str, Counter]:
    """성분 코드 → 단일 성분 유효 완제품(일반+전문)의 ATC 빈도.
    단일 = 성분 이름이 하나 (같은 이름의 DUR 코드가 둘인 나프록센 D000195·D000982도 단일)"""
    names = names or {}
    by_seq: dict[str, set] = defaultdict(set)
    for seq, code in g.contains:
        by_seq[seq].add(code)
    out: dict[str, Counter] = defaultdict(Counter)
    for seq, codes in by_seq.items():
        d = g.drugs.get(seq) or {}
        atc = first_atc(d.get("atc_code", ""))
        if not (atc and d.get("is_active") and d.get("is_finished_drug")):
            continue
        if len({names.get(c) or c for c in codes}) == 1:
            for c in codes:
                out[c][atc] += 1
    return out


def ingredient_atcs(cnt: Counter) -> list[str]:
    """성분이 쓰는 ATC: 제품 MIN_PRODUCTS개 이상이거나 절반 이상인 것 모두 (케토프로펜 먹는 약 M01AE03·붙이는 약 M02AA10,
    아스피린 N02BA01·B01AC06). 한두 제품의 잘못 적힌 ATC는 빠진다"""
    total = sum(cnt.values())
    return sorted(a for a, n in cnt.items() if n >= MIN_PRODUCTS or n / total >= 0.5)


MIN_PRODUCTS = 2


def in_class(atc: str, cls: dict) -> bool:
    return bool(atc) and atc not in set(cls.get("exclude", [])) and any(atc.startswith(p) for p in cls["atc"])


def build_members(classes: list[dict], ing_atc: dict[str, Counter], names: dict[str, str]) -> dict[str, list[dict]]:
    """계열 → [{code, name, atc, by}]. 성분 ATC는 가장 많은 것. 직접 적은 성분은 이름이 같은 성분 코드"""
    atcs = {c: ingredient_atcs(cnt) for c, cnt in ing_atc.items() if cnt and not HERBAL_RE.search(names.get(c, ""))}
    top = {c: ", ".join(a) for c, a in atcs.items()}
    out = {}
    for cls in classes:
        mem = [{"code": c, "name": names.get(c, ""), "atc": ", ".join(x for x in a if in_class(x, cls)), "by": "atc"}
               for c, a in atcs.items() if any(in_class(x, cls) for x in a)]
        have = {m["code"] for m in mem}
        for n, why in cls.get("extra", []):              # 이름 앞부분이 같은 성분 ('콜레스티라민' → 콜레스티라민수지)
            for c, name in names.items():
                if name.startswith(n) and c not in have:
                    mem.append({"code": c, "name": name, "atc": top.get(c, ""), "by": f"직접: {why}"})
                    have.add(c)
        for part in cls.get("name_contains", []):
            for c, name in names.items():
                if part in name and c not in have and not ISOTOPE_RE.search(name):
                    mem.append({"code": c, "name": name, "atc": top.get(c, ""), "by": f"이름에 '{part}'"})
                    have.add(c)
        out[cls["name"]] = sorted(mem, key=lambda m: (m["atc"], m["name"]))
    return out


def label_terms(products: list[dict], E, keys) -> tuple[Counter, Counter, Counter]:
    """병용 조항 항목의 '…제/…약' 표현과 별칭 출현을 문서(제품) 수로 센다 → (표현 otc, 표현 rx, 계열 문서 수)"""
    t_otc, t_rx, cls_docs = Counter(), Counter(), Counter()
    for p in products:
        m = p.get("metadata", {})
        caution = (p.get("sections") or {}).get("caution") or ""
        if not caution or not (m.get("is_active") and m.get("is_finished_drug")):
            continue
        terms, hit = set(), set()
        for title, body in E.split_articles(caution):
            kind = E.classify_article(title)
            if kind == "skip":
                continue
            for item in E.split_items(body):
                cue = bool(E.INTERACTION_CUE.search(item))
                if kind == "contra" and not E.TAKING_CUE.search(item):
                    continue
                if kind in ("consult", "other", "untitled") and not cue:
                    continue
                text = E.normalize_spelling(item)
                terms |= label_phrases(text, keys)
                flat = squash(text).lower()
                hit |= {name for k, name in keys if k in flat}
        (t_rx if "전문" in (m.get("etc_otc") or "") else t_otc).update(terms)
        cls_docs.update(hit)
    return t_otc, t_rx, cls_docs


def coverage(t_otc: Counter, t_rx: Counter, keys, top_n: int) -> dict:
    """효소·수송체 기준 표현(NONCLASS_RE)은 계열이 아니라 분모에서 뺀다"""
    total = Counter({w: n for w, n in (t_otc + t_rx).items() if not NONCLASS_RE.search(w)})
    top = total.most_common(top_n)
    mapped = [(w, n) for w, n in top if class_of(w, keys)]
    return {"top": top, "terms": len(mapped), "docs": sum(n for _, n in mapped), "all_docs": sum(n for _, n in top)}


def write(classes, members, t_otc, t_rx, cls_docs, keys, top_n: int, generated: str) -> None:
    DATA_PATH.write_text(json.dumps({
        "version": VERSION, "generated_at": generated, "source": ATC_SOURCE,
        "classes": [{"name": c["name"], "aliases": c["aliases"], "atc": c["atc"], "exclude": c.get("exclude", []),
                     "name_contains": c.get("name_contains", []), "basis": c["basis"],
                     "judge": c["name"] not in JUDGE_OFF, "members": members[c["name"]]} for c in classes]},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cov = {n: coverage(t_otc, t_rx, keys, n) for n in (30, 50, top_n)}
    lines = [f"# 약효 계열 사전 ({VERSION}, #141)", "",
             "`de/scripts/checks/build_drug_classes.py` 출력. 성분 ATC = 그 성분의 단일 성분 유효 완제품(일반+전문) ATC 중 가장 많은 것. "
             f"ATC 출처: {ATC_SOURCE}.", "", "## 라벨 계열 표현 커버리지", "",
             "병용 조항 항목(상호작용·복용 금지·상의·기타 주의 중 병용 표현이 있는 항목)의 '…제/…약' 표현을 문서 수로 센 상위 표현 중 "
             "사전 별칭으로 끝나는 표현의 비율. '억제제'처럼 앞말 없이는 뜻이 없는 끝말과 '…성/계/용' 앞말은 앞 낱말과 이어 셈. "
             "효소·수송체 기준 표현(CYP·P-gp·UGT 등)은 분모에서 뺌.", "", "| 상위 | 덮인 표현 | 덮인 문서 비율 |", "|---|---:|---:|"]
    for n, c in cov.items():
        lines.append(f"| {n} | {c['terms']}/{n} | {c['docs'] / max(c['all_docs'], 1):.1%} |")
    lines += ["", "## 계열", "", "| 계열 | ATC | 성분 (ATC / 직접) | 라벨 문서 | 대표 성분 | 근거 |", "|---|---|---:|---:|---|---|"]
    for c in classes:
        mem = members[c["name"]]
        n_atc = sum(m["by"] == "atc" for m in mem)
        ex = ", ".join(m["name"] for m in mem[:6])
        atc = ", ".join(c["atc"]) + (f" (제외 {', '.join(c['exclude'])})" if c.get("exclude") else "")
        lines.append(f"| {c['name']} | {atc} | {n_atc} / {len(mem) - n_atc} | {cls_docs.get(c['name'], 0):,} | {ex} | {c['basis']} |")
    nonclass = Counter({w: n for w, n in (t_otc + t_rx).items() if NONCLASS_RE.search(w)}).most_common(20)
    lines += ["", "## 효소·수송체 기준 표현 (계열 아님, 커버리지 분모에서 뺌, 상위 20)", "", "| 표현 | 일반 | 전문 |", "|---|---:|---:|"]
    lines += [f"| {w} | {t_otc[w]:,} | {t_rx[w]:,} |" for w, _ in nonclass]
    lines += ["", f"## 라벨 표현 상위 {top_n} (문서 수, 효소·수송체 기준 제외)", "", "| 표현 | 일반 | 전문 | 계열 |", "|---|---:|---:|---|"]
    for w, _ in cov[top_n]["top"]:
        lines.append(f"| {w} | {t_otc[w]:,} | {t_rx[w]:,} | {class_of(w, keys) or '—'} |")
    DOC_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def silver_payload(data: dict) -> dict:
    """data/drug_classes.json → silver 형식 (load_graph.latest_items가 items를 읽음)"""
    return {"count": len(data["classes"]), "version": data.get("version"), "generated_at": data.get("generated_at"),
            "items": data["classes"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=100, help="커버리지·표현 표 상위 수")
    ap.add_argument("--upload", action="store_true", help="silver/drug_classes/<RUN_DATE>/ 에 업로드")
    args = ap.parse_args()
    import etl_label_interaction as E
    from loguru import logger

    products, g, _ = E.load_inputs()
    names = {c: e.get("name_kor", "") for c, e in g.ingredients.items()}
    members = build_members(CLASSES, ingredient_atc(g, names), names)
    keys = alias_keys(CLASSES)
    t_otc, t_rx, cls_docs = label_terms(products, E, keys)
    write(CLASSES, members, t_otc, t_rx, cls_docs, keys, args.top, datetime.now().isoformat(timespec="seconds"))
    for n in (30, 50, args.top):
        c = coverage(t_otc, t_rx, keys, n)
        logger.info(f"  상위 {n} 표현 중 덮임 {c['terms']} (문서 {c['docs'] / max(c['all_docs'], 1):.1%})")
    logger.info(f"기록: {DATA_PATH}, {DOC_PATH}")
    if args.upload:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        key = E.silver_key("drug_classes", "drug_classes.json")
        E._put_with_retry(silver_payload(data), key)
        logger.info(f"업로드: {key} ({data.get('version')} 계열 {len(data['classes'])}개)")


if __name__ == "__main__":
    main()
