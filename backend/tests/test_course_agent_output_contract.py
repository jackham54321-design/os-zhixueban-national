from os_agent_system.modules.qa.course_agent_contract import AgentCandidate
from os_agent_system.modules.qa.course_agent_prompt import ANSWER_RULES


def test_model_instructions_match_the_validated_paragraph_limit() -> None:
    maximum = AgentCandidate.model_json_schema()["properties"]["paragraphs"]["maxItems"]
    assert f"paragraphs最多{maximum}段" in ANSWER_RULES
