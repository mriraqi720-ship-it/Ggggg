"""Database models package for Takhedrology bot.

This package contains all SQLAlchemy models organized by module.
Models are implemented following the approved architecture.
"""

from src.models.airway_detail import AirwayDetail
from src.models.content_node import ContentNode
from src.models.content_node_page import ContentNodePage
from src.models.content_node_reference import ContentNodeReference
from src.models.content_node_media import content_node_media
from src.models.calculator_config import CalculatorConfig
from src.models.calculator_content import CalculatorContent
from src.models.calculator_detail import CalculatorDetail
from src.models.clinical_note import ClinicalNote
from src.models.content_status import ContentStatus
from src.models.difficulty_level import DifficultyLevel
from src.models.drug_detail import DrugDetail
from src.models.image_type import ImageType
from src.models.lecture_detail import LectureDetail
from src.models.mcq_question import MCQQuestion
from src.models.media import Media
from src.models.media_type import MediaType
from src.models.module import Module
from src.models.platform import Platform
from src.models.protocol_detail import ProtocolDetail
from src.models.reference import Reference
from src.models.reference_type import ReferenceType
from src.models.relation_type import RelationType
from src.models.tag import Tag
from src.models.topic import Topic
from src.models.topic_mcq import topic_mcqs
from src.models.topic_media import topic_media
from src.models.topic_prerequisite import topic_prerequisites
from src.models.topic_relation import topic_relations
from src.models.topic_revision import TopicRevision
from src.models.topic_revision_media import topic_revision_media
from src.models.topic_section import TopicSection
from src.models.topic_tag import topic_tags
from src.models.section_media import section_media
from src.models.user import User
from src.models.user_quiz_progress import UserQuizProgress
from src.models.user_role import UserRole
from src.models.ventilator_detail import VentilatorDetail

# Export all models
__all__ = [
    # Reference tables
    "AirwayDetail",
    "ContentNode",
    "ContentNodeReference",
    "content_node_media",
    "CalculatorConfig",
    "CalculatorContent",
    "CalculatorDetail",
    "ClinicalNote",
    "ContentStatus",
    "DifficultyLevel",
    "DrugDetail",
    "ImageType",
    "LectureDetail",
    "MCQQuestion",
    "Media",
    "MediaType",
    "Module",
    "Platform",
    "ProtocolDetail",
    "Reference",
    "ReferenceType",
    "RelationType",
    "Tag",
    "Topic",
    "TopicRevision",
    "TopicSection",
    # User models
    "User",
    "UserQuizProgress",
    "UserRole",
    "VentilatorDetail",
    "topic_mcqs",
    "topic_media",
    "topic_prerequisites",
    "topic_relations",
    # Junction tables
    "topic_revision_media",
    "topic_tags",
    "section_media",
]
