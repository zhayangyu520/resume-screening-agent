"""演示用虚构数据：提供岗位、简历、证据、评分结果和任务快照，供前端与 Agent 骨架联调。

职责：开发和测试使用的内存样例数据定义。
上游调用方：开发演示、单测夹具。
下游依赖：contracts 和本地数据结构。
"""

from datetime import UTC, datetime

from app.schemas.contracts import (
    EducationItem,
    EvidenceRef,
    ExperienceItem,
    HardConditionResult,
    HumanDisposition,
    ParsedJD,
    ParseStatus,
    ProjectItem,
    RankingCandidateView,
    ResumeParsed,
    RuleCondition,
    ScoreBreakdown,
    ScreeningEligibility,
    ScreeningResult,
    SkillItem,
    SkillMatchItem,
    SkillMatchStatus,
    SkillRuleGroup,
    TaskSnapshot,
    TaskStatus,
)

NOW = datetime(2026, 12, 14, tzinfo=UTC)

EVIDENCE_EDU = EvidenceRef(
    evidence_id="ev-edu-001",
    field_path="education[0].degree",
    quote="2023 年获得计算机科学与技术专业学士学位",
    page_no=1,
    paragraph_no=3,
    char_start=120,
    char_end=151,
    source_file_hash="demo-hash",
)

EVIDENCE_SKILL = EvidenceRef(
    evidence_id="ev-skill-001",
    field_path="skills[0].name",
    quote="使用 Java 和 Spring Boot 开发订单管理系统",
    page_no=2,
    paragraph_no=1,
    source_type="model",
)

SAMPLE_JD = ParsedJD(
    job_id="JOB-001",
    version_no=1,
    title="Java 后端开发工程师",
    hard_conditions=[
        RuleCondition(
            rule_id="edu-001",
            type="education",
            operator="gte",
            value="本科",
            mandatory=True,
            evidence=[],
        ),
        RuleCondition(
            rule_id="exp-001",
            type="experience_years",
            operator="gte",
            value=2,
            mandatory=True,
            evidence=[],
        ),
    ],
    skill_groups=[
        SkillRuleGroup(group_id="skill-java", operator="all_of", skills=["Java"], weight=1.0),
        SkillRuleGroup(
            group_id="skill-spring", operator="any_of", skills=["Spring Boot", "Spring"], weight=0.8
        ),
        SkillRuleGroup(group_id="skill-mysql", operator="all_of", skills=["MySQL"], weight=0.7),
    ],
    soft_requirements=["良好的沟通能力", "团队协作经验"],
    parse_status=ParseStatus.SUCCESS,
)

SAMPLE_RESUME = ResumeParsed(
    resume_version_id="RESUME-V-001",
    preferred_city="上海",
    job_intent="Java 后端开发",
    education=[
        EducationItem(
            school="虚构理工大学",
            degree="本科",
            major="计算机科学与技术",
            start_date="2019-09",
            end_date="2023-06",
            graduation_year=2023,
            evidence=[EVIDENCE_EDU],
        )
    ],
    experiences=[
        ExperienceItem(
            company="虚构科技有限公司",
            title="Java 开发工程师",
            employment_type="full_time",
            start_date="2023-07",
            end_date=None,
            responsibilities=["开发订单系统", "维护接口服务"],
            achievements=["接口 P95 延迟降低 20%"],
            evidence=[EVIDENCE_SKILL],
        )
    ],
    projects=[
        ProjectItem(
            name="订单管理系统",
            role="后端开发",
            tech_stack=["Java", "Spring Boot", "MySQL"],
            responsibilities=["负责订单和库存接口"],
            achievements=["支持日均 1 万订单"],
            evidence=[EVIDENCE_SKILL],
        )
    ],
    skills=[
        SkillItem(name="Java", context="订单系统", evidence=[EVIDENCE_SKILL]),
        SkillItem(name="Spring Boot", evidence=[EVIDENCE_SKILL]),
        SkillItem(name="MySQL"),
    ],
    certificates=[],
    parse_status=ParseStatus.PARTIAL,
    missing_fields=["certificates"],
)

SAMPLE_RANKING_VIEW = RankingCandidateView(
    candidate_code="CAND-7F3A",
    resume_version_id=SAMPLE_RESUME.resume_version_id,
    education=SAMPLE_RESUME.education,
    experiences=SAMPLE_RESUME.experiences,
    projects=SAMPLE_RESUME.projects,
    skills=SAMPLE_RESUME.skills,
    certificates=SAMPLE_RESUME.certificates,
)

SAMPLE_RESULT = ScreeningResult(
    result_id="RESULT-001",
    task_id="TASK-20261214-001",
    candidate_code="CAND-7F3A",
    eligibility=ScreeningEligibility.ELIGIBLE,
    human_disposition=HumanDisposition.UNREVIEWED,
    scores=ScoreBreakdown(skill_score=82, experience_score=76, project_score=88, total_score=82.4),
    evidence_coverage=0.9,
    skill_matches=[
        SkillMatchItem(
            skill="Java",
            status=SkillMatchStatus.DIRECT,
            evidence_ids=["ev-skill-001"],
            explanation="简历明确使用 Java 开发项目",
        ),
        SkillMatchItem(
            skill="Spring Boot",
            status=SkillMatchStatus.DIRECT,
            evidence_ids=["ev-skill-001"],
            explanation="项目经历直接出现 Spring Boot",
        ),
        SkillMatchItem(
            skill="MySQL",
            status=SkillMatchStatus.ADJACENT,
            evidence_ids=[],
            explanation="技能列表出现 MySQL，但项目证据不足",
        ),
    ],
    hard_conditions=[
        HardConditionResult(
            rule_id="edu-001",
            type="education",
            result="pass",
            expected="本科",
            actual="本科",
            evidence_ids=["ev-edu-001"],
            reason="学历满足要求",
        ),
        HardConditionResult(
            rule_id="exp-001",
            type="experience_years",
            result="pass",
            expected=2,
            actual=3,
            evidence_ids=["ev-skill-001"],
            reason="全职工作年限满足要求",
        ),
    ],
    ranking_reasons=["Java 与 Spring Boot 直接命中", "项目经历与岗位方向高度相关"],
    profile_summary="具有 Java 后端项目经历，主要亮点是订单系统开发和 Spring Boot 使用。",
    evidence=[EVIDENCE_EDU, EVIDENCE_SKILL],
)

SAMPLE_SNAPSHOT = TaskSnapshot(
    job_version_id="JOB-001-V1",
    resume_batch_id="BATCH-001",
    model_version="deepseek-chat",
    prompt_version="resume-v1",
    rule_version="rules-v1",
    weight_version="weights-v1",
    input_hash="demo-input-hash",
)

SAMPLE_TASK_STATUS = TaskStatus.COMPLETED
