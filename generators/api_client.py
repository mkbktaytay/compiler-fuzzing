"""Provider transport only; no generation feedback or repair lives here."""
import os
import time
from openai import OpenAI, APIConnectionError, APITimeoutError, APIStatusError
from pipeline.common import append, now

class RequestLimit(RuntimeError):
    pass

class APIClient:
    def __init__(self, settings, ledger, max_requests=None):
        self.settings, self.ledger = settings, ledger
        self.model = os.getenv('LLM_MODEL') or os.getenv(settings['model_env']) or os.getenv('OPENAI_MODEL') or settings['default_model']
        if not os.getenv('LLM_API_KEY'):
            raise RuntimeError('Set LLM_API_KEY or configure the ignored .env file')
        self.base_url = os.getenv('LLM_BASE_URL')
        if not self.base_url:
            raise RuntimeError('Set exported LLM_BASE_URL; no fallback to another provider is allowed')
        self.client = OpenAI(api_key=os.environ['LLM_API_KEY'], base_url=self.base_url,
                             timeout=settings['request_timeout'], max_retries=0)
        self.requests = 0
        self.max_requests = max_requests or settings['max_requests']
        self.total_known = 0.0

    def generate(self, prompt, case_id, parameters=None):
        parameters = parameters or {}
        records = []
        for retry in range(self.settings['transport_retries'] + 1):
            if self.requests >= self.max_requests:
                if records:
                    return None, records
                raise RequestLimit('API request budget exhausted; no extra request sent')
            self.requests += 1
            start = time.monotonic()
            r = {'case_id': case_id, 'model': self.model, 'base_url': self.base_url,
                 'prompt': prompt, 'request_parameters': parameters, 'request_index': self.requests, 'retry': retry, 'timestamp': now(),
                 'pricing_cny_per_million': self.settings['pricing_cny_per_million'],
                 'protocol': self.settings['protocol'], 'enable_thinking': self.settings['enable_thinking']}
            try:
                extra = {'enable_thinking': self.settings['enable_thinking']} if 'qwen' in self.model.lower() else {}
                if 'deepseek' in self.model.lower():
                    extra = {'thinking': {'type': 'enabled' if self.settings['enable_thinking'] else 'disabled'}}
                kwargs = {'model': self.model, 'extra_body': extra}
                if self.settings['send_temperature']:
                    kwargs['temperature'] = self.settings['temperature']
                for key in ('temperature','top_p','stop','presence_penalty'):
                    if key in parameters: kwargs[key] = parameters[key]
                if 'top_k' in parameters:kwargs['extra_body']['top_k']=parameters['top_k']
                if 'timeout' in parameters:kwargs['timeout']=parameters['timeout']
                output_limit = parameters.get('max_output_tokens', self.settings['max_output_tokens'])
                if self.settings['protocol'] == 'responses':
                    response = self.client.responses.create(input=prompt,
                        max_output_tokens=output_limit, **kwargs)
                    content = response.output_text
                    finish_reason = getattr(response,'status',None)
                elif self.settings['protocol'] == 'chat_completions':
                    response = self.client.chat.completions.create(messages=prompt if isinstance(prompt, list) else [{'role':'user','content':prompt}],
                        max_tokens=output_limit, **kwargs)
                    content = response.choices[0].message.content or ''
                    finish_reason = getattr(response.choices[0],'finish_reason',None)
                else:
                    raise ValueError('Unknown API protocol')
                usage = response.usage.model_dump() if response.usage else None
                price = self.price(usage)
                if price is not None:
                    self.total_known += price
                r.update(status='SUCCESS', response_id=response.id, returned_model=response.model, usage=usage,finish_reason=finish_reason,
                         cache_breakdown_missing=not bool(usage and ((usage.get('prompt_tokens_details') or usage.get('input_tokens_details') or {}).get('cached_tokens') is not None or usage.get('prompt_cache_hit_tokens') is not None)),
                         cost_cny=price, seconds=time.monotonic()-start, response=content)
                append(self.ledger, r); records.append(r)
                print(f"[{self.model}] API cost CNY {price if price is not None else 'unknown'}; cumulative known CNY {self.total_known:.6f}", flush=True)
                return content, records
            except (APIConnectionError, APITimeoutError, APIStatusError) as exc:
                code = getattr(exc, 'status_code', None)
                retryable = code is None or code in (408, 409, 429) or code >= 500
                # Do not serialize SDK exception text: provider errors can echo secrets.
                r.update(status='API_ERROR', error_type=type(exc).__name__, http_status=code,
                         seconds=time.monotonic()-start, cost_cny=None, billing_status='unknown')
                append(self.ledger, r); records.append(r)
                print(f'API transport failure {type(exc).__name__}; retry={retry}; charge unknown', flush=True)
                if not retryable or retry == self.settings['transport_retries']:
                    return None, records
        return None, records

    def price(self, usage):
        if not usage:
            return None
        inp = usage.get('prompt_tokens', usage.get('input_tokens'))
        out = usage.get('completion_tokens', usage.get('output_tokens'))
        if inp is None or out is None:
            return None
        details = usage.get('prompt_tokens_details') or usage.get('input_tokens_details') or {}
        cached = details.get('cached_tokens', usage.get('prompt_cache_hit_tokens'))
        if cached is None:
            # Record the missing breakdown; estimate assuming no cache discount.
            cached = 0
        p = self.settings['pricing_cny_per_million']
        return ((inp-cached)*p['input'] + cached*p['cached_input'] + out*p['output']) / 1_000_000
