from __future__ import annotations
import numpy as np
import torch
import jax
from openpi.models import model as _model
class IndexedDataset(torch.utils.data.Dataset):
    def __init__(self, dataset: _data.Dataset, sample_episode_indices: np.ndarray):
        self._dataset = dataset
        self._sample_episode_indices = np.asarray(sample_episode_indices, dtype=np.int64)

    def __getitem__(self, index):
        sample = dict(self._dataset[index])
        sample["data_index"] = np.int64(index)
        sample["episode_index"] = np.int64(self._sample_episode_indices[index])
        return sample

    def __len__(self):
        return len(self._dataset)
class FixedIndexSubset(torch.utils.data.Dataset):
    def __init__(self, dataset: torch.utils.data.Dataset, indices: np.ndarray):
        self._dataset = dataset
        self._indices = np.asarray(indices, dtype=np.int64)

    def __getitem__(self, index):
        return self._dataset[int(self._indices[index])]

    def __len__(self):
        return len(self._indices)
def batch_to_model_inputs(batch, device):
    batch = jax.tree.map(torch.as_tensor, batch)
    data_indices = batch.pop("data_index").to(device=device, dtype=torch.long)
    episode_indices = batch.pop("episode_index").to(device=device, dtype=torch.long)
    observation = _model.Observation.from_dict(batch)
    observation = jax.tree.map(lambda x: x.to(device), observation)
    actions = batch["actions"].to(device=device, dtype=torch.float32)
    return observation, actions, data_indices, episode_indices
def compute_per_sample_losses(model, observation, actions, *, noise=None, time=None):
    losses = model(observation, actions, noise=noise, time=time)
    if isinstance(losses, list | tuple):
        losses = torch.stack(losses)
    elif not isinstance(losses, torch.Tensor):
        losses = torch.tensor(losses, device=actions.device, dtype=torch.float32)
    if losses.ndim == 0:
        losses = losses[None]
    return losses.reshape(losses.shape[0], -1).mean(dim=1)
def make_fixed_score_noise(model_cfg, *, seed: int, device: torch.device) -> torch.Tensor:
    generator = torch.Generator(device="cpu")
    generator.manual_seed(int(seed))
    noise = torch.randn(
        (1, int(model_cfg.action_horizon), int(model_cfg.action_dim)),
        generator=generator,
        dtype=torch.float32,
    )
    return noise.to(device=device, non_blocking=True)
def make_fixed_score_time(batch_size: int, *, device: torch.device) -> torch.Tensor:
    return torch.full((int(batch_size),), 0.6, device=device, dtype=torch.float32)
class EpisodeScoreTracker:
    def __init__(
        self,
        all_episode_ids: np.ndarray,
        train_episode_to_indices: dict[int, np.ndarray],
        sample_episode_indices: np.ndarray,
        device: torch.device,
    ):
        self._episode_ids = np.asarray(all_episode_ids, dtype=np.int64)
        self._train_episode_to_indices = {int(k): np.asarray(v, dtype=np.int64) for k, v in train_episode_to_indices.items()}
        self._sample_episode_indices = np.asarray(sample_episode_indices, dtype=np.int64)
        self._episode_id_to_pos = {int(ep): idx for idx, ep in enumerate(self._episode_ids.tolist())}
        self._device = device
        self._episode_cosine_score_sums = torch.zeros(len(self._episode_ids), device=device, dtype=torch.float32)
        self._episode_seen_samples = torch.zeros(len(self._episode_ids), device=device, dtype=torch.float32)
        self._sample_cosine_score_sums = torch.zeros(len(self._sample_episode_indices), device=device, dtype=torch.float32)
        self._sample_score_counts = torch.zeros(len(self._sample_episode_indices), device=device, dtype=torch.float32)

    def load_state(
        self,
        cosine_score_sums: torch.Tensor,
        seen_samples: torch.Tensor,
        sample_cosine_score_sums: torch.Tensor,
        sample_score_counts: torch.Tensor,
    ):
        for target, source in zip(
            (
                self._episode_cosine_score_sums,
                self._episode_seen_samples,
                self._sample_cosine_score_sums,
                self._sample_score_counts,
            ),
            (cosine_score_sums, seen_samples, sample_cosine_score_sums, sample_score_counts),
            strict=True,
        ):
            if target.shape != source.shape:
                raise ValueError("Loaded cosine score state has incompatible shape.")
            target.copy_(source)

    def update(
        self,
        data_indices: torch.Tensor,
        sample_cosine_scores: torch.Tensor,
    ) -> torch.Tensor:
        data_indices = data_indices.to(device=self._device, dtype=torch.long)
        sample_cosine_scores = sample_cosine_scores.detach().to(device=self._device, dtype=torch.float32)
        if data_indices.numel() == 0:
            empty = torch.empty(0, device=self._device, dtype=torch.float32)
            return empty

        self._sample_cosine_score_sums.index_add_(0, data_indices, sample_cosine_scores)
        self._sample_score_counts.index_add_(0, data_indices, torch.ones_like(sample_cosine_scores, dtype=torch.float32))

        batch_episode_indices = torch.as_tensor(
            self._sample_episode_indices[data_indices.detach().cpu().numpy()],
            device=self._device,
            dtype=torch.long,
        )
        unique_eps, inverse = torch.unique(batch_episode_indices, sorted=False, return_inverse=True)
        grouped_cosine_scores = torch.zeros(unique_eps.shape[0], device=self._device, dtype=torch.float32)
        grouped_counts = torch.zeros(unique_eps.shape[0], device=self._device, dtype=torch.float32)
        grouped_cosine_scores.index_add_(0, inverse, sample_cosine_scores)
        grouped_counts.index_add_(0, inverse, torch.ones_like(sample_cosine_scores, dtype=torch.float32))

        positions = torch.as_tensor(
            [self._episode_id_to_pos[int(ep)] for ep in unique_eps.detach().cpu().tolist()],
            device=self._device,
            dtype=torch.long,
        )
        self._episode_cosine_score_sums.index_add_(0, positions, grouped_cosine_scores)
        self._episode_seen_samples.index_add_(0, positions, grouped_counts)
        return grouped_cosine_scores / grouped_counts.clamp_min(1.0)

    def cloned_state(self) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        return (
            self._episode_cosine_score_sums.detach().clone(),
            self._episode_seen_samples.detach().clone(),
            self._sample_cosine_score_sums.detach().clone(),
            self._sample_score_counts.detach().clone(),
        )

    def materialize_sample_backfill(
        self,
        cosine_score_sums: torch.Tensor,
        seen_samples: torch.Tensor,
        sample_cosine_score_sums: torch.Tensor,
        sample_score_counts: torch.Tensor,
    ):
        episode_avg_cosine_scores = torch.where(
            seen_samples > 0,
            cosine_score_sums / seen_samples.clamp_min(1.0),
            torch.zeros_like(cosine_score_sums),
        )
        sample_cosine_scores = torch.where(
            sample_score_counts > 0,
            sample_cosine_score_sums / sample_score_counts.clamp_min(1.0),
            torch.zeros_like(sample_cosine_score_sums),
        ).cpu()
        for episode_id, sample_indices in self._train_episode_to_indices.items():
            pos = self._episode_id_to_pos[int(episode_id)]
            unseen_mask = sample_score_counts[sample_indices] <= 0
            if unseen_mask.any():
                unseen_indices = sample_indices[unseen_mask.cpu().numpy()]
                sample_cosine_scores[unseen_indices] = episode_avg_cosine_scores[pos].cpu()
        return episode_avg_cosine_scores.cpu(), sample_cosine_scores
