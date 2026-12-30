package orders.authz_test

import data.orders.authz

order := {"tenant": "north", "customer": "ada", "status": "open"}

subject(id, roles) := {"id": id, "roles": roles, "tenant": "north"}

ask(who, action, changes) := {
	"subject": who,
	"action": action,
	"order": object.union(order, changes),
}

test_decisions[note] if {
	some note, [who, action, allow] in {
		"a customer reads their own": [subject("ada", ["customer"]), "orders:read", true],
		"a customer reads no other's": [subject("bob", ["customer"]), "orders:read", false],
		"support cancels for a customer": [subject("eve", ["support"]), "orders:cancel", true],
		"support ships nothing": [subject("eve", ["support"]), "orders:ship", false],
		"the warehouse ships": [subject("joe", ["warehouse"]), "orders:ship", true],
		"one role of two is enough": [subject("bob", ["customer", "support"]), "orders:read", true],
		"a role nobody defined": [subject("ada", ["admin"]), "orders:read", false],
	}
	authz.decision.allow == allow with input as ask(who, action, {})
}

test_another_tenants_order_is_out_of_reach if {
	authz.decision == {
		"allow": false,
		"reason": "the order belongs to another tenant",
	} with input as ask(subject("eve", ["support"]), "orders:read", {"tenant": "south"})
}

test_a_subject_without_a_tenant_is_nobodys if {
	who := {"id": "ada", "roles": ["customer"]}
	not authz.decision.allow with input as ask(who, "orders:read", {})
}

test_a_shipped_order_can_be_read_but_not_cancelled if {
	ada := subject("ada", ["customer"])
	authz.decision.allow with input as ask(ada, "orders:read", {"status": "shipped"})
	not authz.decision.allow with input as ask(ada, "orders:cancel", {"status": "shipped"})
}

test_the_grants_are_data if {
	grants := {"auditor": [{"actions": ["orders:read"]}]}
	decision := authz.decision with input as ask(subject("kim", ["auditor"]), "orders:read", {})
		with data.orders.grants as grants
	decision == {"allow": true, "reason": "granted to auditor"}
}
