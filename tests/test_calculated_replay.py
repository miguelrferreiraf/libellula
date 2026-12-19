import unittest

import numpy as np
import pandas as pd
import torch

from src.libellula.features import FIRST_PREDICTION
from src.libellula.replay import (
    DEFAULT_CHECKPOINT,
    DEFAULT_CSV,
    DEFAULT_STATE,
    DEFAULT_TFT,
    calculate_stages,
    load_bars,
    replay,
)
from src.libellula.rl_policy import load_agent


class CalculatedReplayTest(unittest.TestCase):
    def test_state_matches_reference_and_needs_no_future_bar(self):
        torch.set_num_threads(2)
        bars = load_bars(DEFAULT_CSV, include_change=True)
        agent = load_agent(DEFAULT_CHECKPOINT)
        columns = agent["feature_columns"]
        end = FIRST_PREDICTION + pd.Timedelta(days=7)
        prefix = bars.loc[:FIRST_PREDICTION]
        extended = bars.loc[:end]

        state, stages = calculate_stages(prefix, DEFAULT_TFT, columns)
        extended_state, extended_stages = calculate_stages(extended, DEFAULT_TFT, columns)
        expected = pd.read_parquet(DEFAULT_STATE).loc[:end, columns]
        self.assertEqual(extended_state.index.tolist(), expected.index.tolist())
        np.testing.assert_allclose(extended_state, expected, atol=2e-7, rtol=1e-6)

        np.testing.assert_allclose(
            state.loc[FIRST_PREDICTION], extended_state.loc[FIRST_PREDICTION],
            atol=1e-9, rtol=1e-6,
        )
        first = list(replay(prefix, state, agent, stages=stages))[-1]
        later = next(
            record for record in replay(extended, extended_state, agent, stages=extended_stages)
            if record["date"] == first["date"]
        )
        self.assertEqual(first["status"], "decision")
        self.assertEqual(first["sacred_outputs"]["direction"], later["sacred_outputs"]["direction"])
        np.testing.assert_allclose(
            list(first["sacred_outputs"].values()), list(later["sacred_outputs"].values()),
            atol=1e-7, rtol=1e-6,
        )
