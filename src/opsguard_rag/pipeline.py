"""Question -> retrieval -> generation -> Phase 1-compatible prediction."""

from opsguard_eval.models import Model, Prediction

from .generation import AnswerGenerator
from .models import GenerationResult, Question, RetrievalConfig, RetrievedChunk
from .retrieval import BM25Retriever


class AnswerTrace(Model):
    question: Question
    retrieved_chunks: list[RetrievedChunk]
    generation: GenerationResult
    prediction: Prediction


class RagPipeline:
    def __init__(
        self, retriever: BM25Retriever, generator: AnswerGenerator, config: RetrievalConfig
    ) -> None:
        self.retriever = retriever
        self.generator = generator
        self.config = config

    def answer(self, question: Question) -> AnswerTrace:
        chunks = self.retriever.retrieve(question.question, self.config)
        generation = self.generator.generate(question, chunks)
        prediction = Prediction(
            question_id=question.question_id,
            answer=generation.response.answer,
            retrieved_chunk_ids=[c.chunk_id for c in chunks],
            cited_chunk_ids=generation.response.cited_chunk_ids,
        )
        return AnswerTrace(
            question=question, retrieved_chunks=chunks, generation=generation, prediction=prediction
        )
