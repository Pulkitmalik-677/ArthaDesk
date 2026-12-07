"""EAF-HAT (research class `EAF_Elite`) network, input builder and span masks.

Copied from the research code `run_entity.py` (SENTIMENT ANALYSIS/Source Code) with the same layer
names, so a state_dict trained by the research script or by `scripts/retrain_eafhat.py` loads here.
Architecture: DeBERTa-v3-base encoder, an entity cross-attention stream, an aspect cross-attention
stream, gated fusion and a 3-class linear layer (negative, neutral, positive).

Training input: "<entity>{ [SENT:contrast]} [SEP] <aspect{ [ctx]}> [SEP] <headline>", max 128 tokens.
At serve time the contrast hint is empty (the app cannot know the other companies' labels).

torch and transformers are imported lazily so the rest of the app imports without them.
"""
from __future__ import annotations

CLASSES = ("negative", "neutral", "positive")
MAX_LEN = 128
ENCODER_ID = "microsoft/deberta-v3-base"

# Values of `eaf_params` in the research config.py (entity stage).
EAF_PARAMS = {
    "lr_encoder": 2e-6, "lr_heads": 8e-5, "lr_layer_decay": 0.90,
    "weight_decay": 0.01, "label_smoothing": 0.06, "focal_gamma": 1.2, "warmup_ratio": 0.06,
    "dropout": 0.20, "rdrop_alpha": 0.25,
    "mha_heads": 12, "fusion_hidden": 1024, "freeze_layers": 5,
    "use_aspect_ctx": True, "use_contrast": True, "adv_mask_prob": 0.08,
    "max_grad_norm": 1.2, "lr_num_cycles": 3.0, "grad_accum_steps": 4,
    "swa_start_epoch": 8, "neutral_weight_boost": 1.5,
    "batch_size": 8, "early_stopping": 8,
}


def build_eaf_text(entity, aspect, text, contrast="", aspect_ctx=""):
    """Same string as the research `build_eaf_texts`. `contrast` and `aspect_ctx` are optional."""
    contrast_part = f" [SENT:{contrast}]" if contrast else ""
    asp = f"{aspect} [{aspect_ctx}]" if aspect_ctx else str(aspect)
    return f"{entity}{contrast_part} [SEP] {asp} [SEP] {text}"


def get_span_masks(sep_token_id, input_ids):
    """Entity span = tokens between the start and the first [SEP]; aspect span = between the first
    and second [SEP] (research `get_span_masks`)."""
    import torch
    ent = torch.zeros_like(input_ids, dtype=torch.float)
    asp = torch.zeros_like(input_ids, dtype=torch.float)
    for i, ids in enumerate(input_ids):
        seps = (ids == sep_token_id).nonzero(as_tuple=True)[0]
        if len(seps) >= 2:
            ent[i, 1:seps[0]] = 1.
            asp[i, seps[0] + 1:seps[1]] = 1.
        elif len(seps) == 1:
            ent[i, 1:seps[0]] = 1.
    return ent, asp


def make_classes():
    """Build the nn.Module classes on first use (keeps torch out of module import)."""
    import torch
    import torch.nn as nn

    class ResidualAttention(nn.Module):
        def __init__(self, dim, heads, dropout):
            super().__init__()
            self.mha = nn.MultiheadAttention(dim, heads, batch_first=True, dropout=dropout)
            self.norm = nn.LayerNorm(dim)
            self.drop = nn.Dropout(dropout)

        def forward(self, query, context, kpm):
            out, _ = self.mha(query, context, context, key_padding_mask=(kpm == 0))
            return self.norm(query + self.drop(out))

    class EAFElite(nn.Module):
        def __init__(self, encoder_path, num_labels=3, pretrained=True, params=None):
            super().__init__()
            from transformers import AutoConfig, AutoModel
            p = dict(EAF_PARAMS, **(params or {}))
            if pretrained:
                self.encoder = AutoModel.from_pretrained(str(encoder_path))
            else:
                self.encoder = AutoModel.from_config(AutoConfig.from_pretrained(str(encoder_path)))
            h = self.encoder.config.hidden_size
            d = p["dropout"]
            self.ent_stream = ResidualAttention(h, p["mha_heads"], d)
            self.asp_stream = ResidualAttention(h, p["mha_heads"], d)
            D = p["fusion_hidden"]
            self.gate = nn.Sequential(nn.Linear(h * 3, D), nn.Sigmoid())
            self.fusion = nn.Sequential(nn.Linear(h * 3, D), nn.LayerNorm(D), nn.GELU(), nn.Dropout(d))
            self.classifier = nn.Linear(D, num_labels)
            nn.init.normal_(self.classifier.weight, std=0.02)
            nn.init.zeros_(self.classifier.bias)

        def forward(self, input_ids, attention_mask, ent_mask, asp_mask):
            enc = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
            eps = 1e-9
            e_rep = (enc * ent_mask.unsqueeze(-1)).sum(1) / ent_mask.sum(1).unsqueeze(-1).clamp(min=eps)
            a_rep = (enc * asp_mask.unsqueeze(-1)).sum(1) / asp_mask.sum(1).unsqueeze(-1).clamp(min=eps)
            e_f = self.ent_stream(e_rep.unsqueeze(1), enc, attention_mask).squeeze(1)
            a_f = self.asp_stream(a_rep.unsqueeze(1), enc, attention_mask).squeeze(1)
            cat = torch.cat([enc[:, 0, :], e_f, a_f], dim=-1)
            return self.classifier(self.gate(cat) * self.fusion(cat))

    return ResidualAttention, EAFElite
