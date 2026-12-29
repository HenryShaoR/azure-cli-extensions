# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock

from azure.cli.core.azclierror import InvalidArgumentValueError, ValidationError

from azext_fleet import custom
from azext_fleet._validators import validate_labels
from azext_fleet.custom import _build_propagation_policy
from azext_fleet.vendored_sdks.v2026_11_02_preview import models
from azext_fleet.vendored_sdks.v2026_11_02_preview.models import (
    PlacementProfile,
    PlacementProfilePatch,
    PlacementV1ClusterResourcePlacementSpec,
    PlacementV1ClusterResourcePlacementSpecPatch,
    PlacementV1PlacementPolicy,
    PlacementV1PlacementPolicyPatch,
    PropagationPolicy,
    PropagationPolicyPatch,
)


class TestManagedNamespaceModels(unittest.TestCase):
    """Verify create and update commands use their corresponding generated model graphs."""

    def test_create_uses_resource_models(self):
        """Create payloads use the normal resource models."""
        policy = _build_propagation_policy(["member-1"])

        self.assertIsInstance(policy, PropagationPolicy)
        self.assertIsInstance(policy.placement_profile, PlacementProfile)
        placement = policy.placement_profile.default_cluster_resource_placement
        self.assertIsInstance(placement, PlacementV1ClusterResourcePlacementSpec)
        self.assertIsInstance(placement.policy, PlacementV1PlacementPolicy)
        self.assertEqual(placement.policy.cluster_names, ["member-1"])
        self.assertEqual(policy.serialize(), {
            "type": "Placement",
            "placementProfile": {
                "defaultClusterResourcePlacement": {
                    "policy": {
                        "placementType": "PickFixed",
                        "clusterNames": ["member-1"],
                    },
                },
            },
        })

    def test_update_uses_patch_models(self):
        """Update payloads use PATCH models without changing the wire shape."""
        policy = _build_propagation_policy(["member-1"], patch=True)

        self.assertIsInstance(policy, PropagationPolicyPatch)
        self.assertIsInstance(policy.placement_profile, PlacementProfilePatch)
        placement = policy.placement_profile.default_cluster_resource_placement
        self.assertIsInstance(placement, PlacementV1ClusterResourcePlacementSpecPatch)
        self.assertIsInstance(placement.policy, PlacementV1PlacementPolicyPatch)
        self.assertEqual(placement.policy.cluster_names, ["member-1"])
        self.assertEqual(policy.serialize(), {
            "type": "Placement",
            "placementProfile": {
                "defaultClusterResourcePlacement": {
                    "policy": {
                        "placementType": "PickFixed",
                        "clusterNames": ["member-1"],
                    },
                },
            },
        })


class TestMemberSelector(unittest.TestCase):
    """Verify that --member-selector places a managed namespace by the labels of the members."""

    selector = {"env": "production", "team": "devops"}
    placement = {
        "policy": {
            "placementType": "PickAll",
            "affinity": {
                "clusterAffinity": {
                    "requiredDuringSchedulingIgnoredDuringExecution": {
                        "clusterSelectorTerms": [{"labelSelector": {"matchLabels": selector}}],
                    },
                },
            },
        },
    }

    def setUp(self):
        self.cmd = mock.Mock()
        self.cmd.get_models = lambda name, **_: getattr(models, name)
        self.client = mock.Mock()
        self.client.get.return_value = models.FleetManagedNamespace.from_dict({
            "name": "namespace-1",
            "location": "westus2",
            "properties": {
                "propagationPolicy": {
                    "type": "Placement",
                    "placementProfile": {"defaultClusterResourcePlacement": self.placement},
                },
            },
        })

    def _update(self, **kwargs):
        custom.update_managed_namespace(self.cmd, self.client, "rg-1", "fleet-1", "namespace-1", **kwargs)

    def test_parses_member_selector(self):
        """A selector is a comma-separated list of labels."""
        self.assertEqual(validate_labels("env=production, team=devops"), self.selector)

    def test_rejects_malformed_member_selector(self):
        """Every label in a selector needs a value."""
        with self.assertRaises(ValueError):
            validate_labels("env=production,team")

    def test_create_uses_member_selector(self):
        """Create payloads select the members by label."""
        policy = _build_propagation_policy(None, member_selector=self.selector)

        self.assertIsInstance(policy, PropagationPolicy)
        placement = policy.serialize()["placementProfile"]["defaultClusterResourcePlacement"]
        self.assertEqual(placement, self.placement)

    def test_update_uses_member_selector(self):
        """Update payloads select the members by label, using PATCH models."""
        self._update(member_selector=self.selector)

        patch = self.client.begin_update.call_args.kwargs["properties"]
        policy = patch.properties.propagation_policy
        self.assertIsInstance(policy, PropagationPolicyPatch)
        placement = policy.serialize()["placementProfile"]["defaultClusterResourcePlacement"]
        self.assertEqual(placement, self.placement)

    def test_update_rejects_another_placement_type(self):
        """The placement type of an existing namespace can't be changed."""
        with self.assertRaises(InvalidArgumentValueError):
            self._update(member_cluster_names=["member-1"])

        self.client.begin_update.assert_not_called()

    def test_create_requires_hub_cluster(self):
        """A namespace can't be created in a fleet without a hub cluster."""
        with mock.patch.object(custom, "cf_fleets") as cf_fleets:
            cf_fleets.return_value.get.return_value = models.Fleet(location="westus2")
            with self.assertRaises(ValidationError):
                custom.create_managed_namespace(
                    self.cmd, self.client, "rg-1", "fleet-1", "namespace-1", member_selector=self.selector)

        self.client.begin_create_or_update.assert_not_called()


if __name__ == "__main__":
    unittest.main()