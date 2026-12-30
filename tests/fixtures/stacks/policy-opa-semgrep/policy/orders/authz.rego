# METADATA
# title: Who may do what with an order
# description: |
#   The order API asks for `decision` before each request, with
#   {"subject": {"id", "roles", "tenant"}, "action", "order": {"tenant", "customer", "status"}}.
package orders.authz

import data.orders.grants

default decision := {"allow": false, "reason": "no role of the subject allows this"}

decision := {"allow": false, "reason": "the order belongs to another tenant"} if {
	other_tenant
} else := {"allow": false, "reason": "a shipped order is not changed any more"} if {
	settled
} else := {"allow": true, "reason": sprintf("granted to %s", [concat(", ", sort(granting))])} if {
	count(granting) > 0
}

# Not `!=`: a subject without a tenant would leave that undefined, and no rule would hold.
other_tenant if not input.subject.tenant == input.order.tenant

settled if {
	input.action in {"orders:update", "orders:cancel"}
	input.order.status == "shipped"
}

granting contains role if {
	some role in input.subject.roles
	some grant in grants[role]
	input.action in grant.actions
	holds(grant)
}

holds(grant) if not grant.only_own

holds(grant) if {
	grant.only_own
	input.order.customer == input.subject.id
}
