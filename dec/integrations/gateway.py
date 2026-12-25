"""Central provider access. Hosted document transfer is opt-in."""

import httpx

from dec.guardrails.policies import request_policy
from dec.guardrails.responses import validate_response
from dec.integrations import embeddings, generation
from dec.knowledge.prompts import prepare_prompt
from dec.observability.tracing import measure


class Gateway:
    # Start in dec/orchestration/subgraphs/shared.py. The workflow has three steps.
    # 1. prepare() builds messages from the question and matching passages.
    # 2. invoke() checks the messages and sends them to the model.
    # 3. validate() checks the reply and its sources.

    def __init__(self, settings, provider=None):
        # Service creates the gateway. Tests can pass a fake provider to avoid a real LLM call.
        self.provider = provider
        self.s = settings

    @property
    def enabled(self):
        # The API, workflows and agents check here whether they can call the LLM.
        s = self.s
        if s.llm_provider == "mock":
            return self.provider is not None
        if not s.remote_allowed or not s.llm_model:
            return False
        if self.provider:
            return True
        if s.llm_provider == "groq":
            return bool(s.llm_api_key)
        return s.llm_provider == "compatible" and bool(s.llm_base_url)

    def invoke(self, turns):
        """Send one chat request and return the reply and token count."""
        # Workflows and agents both come here, even when they build their own messages.
        if not self.enabled:
            raise ValueError("Provider disabled")
        s = self.s
        request_policy(turns, s).enforce()

        # Tests can supply a fake reply without making a network call.
        if self.provider:
            return self.provider(turns), None

        options = {
            "model": s.llm_model,
            "temperature": s.llm_temperature,
            "max_tokens": s.llm_tokens,
        }
        if s.llm_provider == "groq":
            from langchain_groq import ChatGroq

            model = ChatGroq(
                **options,
                api_key=s.llm_api_key,
                timeout=s.llm_timeout,
                max_retries=0,
                base_url=s.llm_base_url or None,
            )
            response = model.invoke(turns)
            text = response.content
            usage = response.usage_metadata or {}
        else:
            reply = self.request("/chat/completions", {**options, "messages": turns})
            text = reply["choices"][0]["message"]["content"]
            usage = reply.get("usage") or {}

        # Providers report usage differently. Record it once for either provider.
        measure(usage)
        return text, usage.get("total_tokens")

    def request(self, path, body):
        # invoke() and embed() use this to send HTTP requests with the same API key and timeout.
        if not self.s.remote_allowed:
            raise ValueError("Remote access disabled")
        headers = {"Authorization": "Bearer " + self.s.llm_api_key} if self.s.llm_api_key else {}
        with httpx.Client(timeout=self.s.llm_timeout, follow_redirects=False, trust_env=False) as client:
            if self.s.databricks_serving:
                # The Databricks URL already selects the model. Use that URL directly.
                if path != "/chat/completions":
                    raise ValueError("Serving endpoint only supports chat")
                path = ""
                body = {k: v for k, v in body.items() if k != "model"}
            r = client.post(self.s.llm_base_url + path, headers=headers, json=body)
            r.raise_for_status()
            return r.json()

    # Keep the names used in shared.py. The functions live in prompts.py and responses.py.
    prepare = staticmethod(prepare_prompt)
    validate = staticmethod(validate_response)

    @property
    def can_embed(self):
        # retrieve() checks whether the provider can turn text into vectors.
        return embeddings.can_embed(self.s)

    def embed(self, texts):
        # retrieve() uses these vectors to find passages with similar meanings.
        return embeddings.embed(self.s, self.request, texts)

    def generate(self, task, request, hits, findings=None):
        # The API connection test calls generate() to try a sample question and get the status.
        return generation.generate(self, task, request, hits, findings)

    def answer(self, question, evidence):
        # tests/test_dec.py uses answer() when it only needs the reply.
        return self.generate("ask", question, evidence)[0]
