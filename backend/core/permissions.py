from rest_framework.permissions import SAFE_METHODS, BasePermission


def is_admin(user):
    return bool(user and user.is_authenticated and (user.role == 'ADMIN' or user.is_superuser))


def user_manages_team(user, team):
    """Admins manage everything; CLUB users manage their own team;
    FEDERATION users manage national teams of their country."""
    if team is None:
        return is_admin(user)
    if is_admin(user):
        return True
    if not (user and user.is_authenticated):
        return False
    if user.role == 'CLUB' and user.team_id:
        return user.team_id == team.id
    if user.role == 'FEDERATION' and user.country_id:
        return bool(team.is_national_team) and team.country_id == user.country_id
    return False


def user_can_set_swimmer_photo(user, swimmer):
    """Who may put a photo on a swimmer: an admin; a club or academy account
    for the swimmers on its roster (current club, or raced for it); a
    federation account for the swimmers of its country."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or swimmer.is_relay_team:
        return False
    if user.role == 'CLUB' and user.team_id:
        from championships.models import Result
        from teams.models import Team
        name = (Team.objects.filter(pk=user.team_id).values_list('name', flat=True).first() or '').strip()
        if not name:
            return False
        return ((swimmer.club or '').strip().lower() == name.lower()
                or Result.objects.filter(swimmer_id=swimmer.pk, team__iexact=name).exists())
    if user.role == 'FEDERATION' and user.country_id:
        return swimmer.nationality_id == user.country_id
    return False


def user_can_edit_coach(user, coach):
    """Who may edit a coach row and its résumé children: an admin; the
    team-portal manager of the coach's team; the coach's own account."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or coach is None:
        return False
    if getattr(user, 'coach_id', None) and user.coach_id == coach.id:
        return True
    team = getattr(coach, 'team', None)
    return team is not None and user_manages_team(user, team)


def user_can_edit_referee(user, referee):
    """Who may edit a referee row and its résumé children: an admin or the
    referee's own account (referees have no team, so no portal manager)."""
    if is_admin(user):
        return True
    if not (user and user.is_authenticated) or referee is None:
        return False
    return bool(getattr(user, 'referee_id', None) and user.referee_id == referee.id)


class CanManageCoach(BasePermission):
    """Coaches directory + résumé rows (Experience/Education/Certification).
    Reads for everyone. Writes for admins, the team-portal manager of the
    coach's team, and the coach's own self-claimed account. Creating a new
    Coach needs a managed `team`; creating a child row needs edit rights on
    the `coach` it hangs off — a self-claimed coach can only touch own rows."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if getattr(view, 'action', None) == 'create':
            # Decide by WHAT the view creates, never by which keys the body
            # happens to carry — a coach account must not mint new Coach rows
            # by sending a `coach` key to /coaches/.
            model = getattr(getattr(view, 'queryset', None), 'model', None)
            if model is not None and model.__name__ == 'Coach':
                from teams.models import Team
                team_id = request.data.get('team')
                return bool(team_id) and user_manages_team(
                    user, Team.objects.filter(pk=team_id).first())
            coach_id = request.data.get('coach')
            if coach_id:
                from coaches.models import Coach
                return user_can_edit_coach(user, Coach.objects.filter(pk=coach_id).first())
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        coach = obj if obj.__class__.__name__ == 'Coach' else getattr(obj, 'coach', None)
        if not user_can_edit_coach(request.user, coach):
            return False
        if is_admin(request.user):
            return True
        # Re-target guards: moving a coach to another team, or a résumé row
        # to another coach, needs edit rights on the DESTINATION too.
        if obj.__class__.__name__ == 'Coach':
            new_team = request.data.get('team')
            if new_team and str(new_team) != str(obj.team_id or ''):
                from teams.models import Team
                return user_manages_team(request.user, Team.objects.filter(pk=new_team).first())
        else:
            new_coach = request.data.get('coach')
            if new_coach and str(new_coach) != str(getattr(obj, 'coach_id', '') or ''):
                from coaches.models import Coach
                return user_can_edit_coach(request.user, Coach.objects.filter(pk=new_coach).first())
        return True


class CanManageReferee(BasePermission):
    """Referees directory + résumé rows. Reads for everyone. Writes for
    admins and the referee's own self-claimed account. Creating a new Referee
    stays admin-only; creating a child row needs edit rights on its `referee`."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if getattr(view, 'action', None) == 'create':
            # Creating a Referee row stays admin-only, whatever the body says.
            model = getattr(getattr(view, 'queryset', None), 'model', None)
            if model is not None and model.__name__ == 'Referee':
                return False
            ref_id = request.data.get('referee')
            if ref_id:
                from referees.models import Referee
                return user_can_edit_referee(user, Referee.objects.filter(pk=ref_id).first())
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        referee = obj if obj.__class__.__name__ == 'Referee' else getattr(obj, 'referee', None)
        if not user_can_edit_referee(request.user, referee):
            return False
        if is_admin(request.user):
            return True
        # Re-target guard: a résumé row may not be moved onto another referee.
        if obj.__class__.__name__ != 'Referee':
            new_ref = request.data.get('referee')
            if new_ref and str(new_ref) != str(getattr(obj, 'referee_id', '') or ''):
                from referees.models import Referee
                return user_can_edit_referee(request.user, Referee.objects.filter(pk=new_ref).first())
        return True


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)


class IsAdminOrReadOnly(BasePermission):
    """Global default: public reads, admin-only writes."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return is_admin(request.user)


class CanEditOwnSwimmer(BasePermission):
    """Reads for everyone; writes for admins or the swimmer's linked account."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        return getattr(request.user, 'swimmer_id', None) == obj.id


class CanManageOwnAcademy(BasePermission):
    """Reads for everyone. Creates are admin-only; object writes for
    admins or the ACADEMY account linked to that academy."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        if not (request.user and request.user.is_authenticated
                and request.user.role == 'ACADEMY'):
            return False
        # An academy account may edit its own page and upload a logo (the
        # upload-logo action is a POST), but must NOT create or delete
        # academies — those stay admin-only.
        return getattr(view, 'action', None) not in ('create', 'destroy')

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if is_admin(request.user):
            return True
        return (getattr(request.user, 'role', None) == 'ACADEMY'
                and request.user.academy_id == obj.id
                and getattr(view, 'action', None) != 'destroy')


class CanManageOwnFederation(BasePermission):
    """Countries: reads for everyone, everything for admins. A FEDERATION
    account may PATCH its own country, and only the federation_* contact and
    social fields (the view enforces the field list)."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS or is_admin(request.user):
            return True
        return bool(request.user and request.user.is_authenticated
                    and request.user.role == 'FEDERATION' and request.method == 'PATCH')

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS or is_admin(request.user):
            return True
        return request.user.role == 'FEDERATION' and request.user.country_id == obj.id


class CanManageTrainingSession(BasePermission):
    """Reads for everyone. Writes for admins, CLUB/FEDERATION accounts on
    their own team's sessions, and ACADEMY accounts on their academy's."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if is_admin(user):
            return True
        if request.method == 'POST':
            team_id = request.data.get('team')
            academy_id = request.data.get('academy')
            if team_id:
                from teams.models import Team
                return user_manages_team(user, Team.objects.filter(pk=team_id).first())
            if academy_id:
                return (getattr(user, 'role', None) == 'ACADEMY'
                        and str(user.academy_id) == str(academy_id))
            return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if is_admin(user):
            return True
        if obj.team_id:
            allowed = user_manages_team(user, obj.team)
        elif obj.academy_id:
            allowed = (getattr(user, 'role', None) == 'ACADEMY'
                       and user.academy_id == obj.academy_id)
        else:
            return False
        if not allowed:
            return False
        # Re-target guard: a session may not be moved into another club's or
        # academy's calendar.
        new_team = request.data.get('team')
        if new_team and str(new_team) != str(obj.team_id or ''):
            from teams.models import Team
            return user_manages_team(user, Team.objects.filter(pk=new_team).first())
        new_academy = request.data.get('academy')
        if new_academy and str(new_academy) != str(obj.academy_id or ''):
            return (getattr(user, 'role', None) == 'ACADEMY'
                    and str(user.academy_id) == str(new_academy))
        return True


class CanManageTeamPortal(BasePermission):
    """Reads for everyone. Creates require a `team` the user manages.
    Object writes require managing the object's team (or the team itself)."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if not (request.user and request.user.is_authenticated):
            return False
        if is_admin(request.user):
            return True
        if request.method == 'POST' and getattr(view, 'action', None) == 'create':
            team_id = request.data.get('team')
            if not team_id:
                return False
            from teams.models import Team
            team = Team.objects.filter(pk=team_id).first()
            return user_manages_team(request.user, team)
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if obj.__class__.__name__ == 'Team':
            team = obj
        elif hasattr(obj, 'team'):
            team = obj.team
        elif hasattr(obj, 'album'):  # MediaItem → Album → Team
            team = getattr(obj.album, 'team', None)
        else:
            team = None
        if not user_manages_team(request.user, team):
            return False
        # an owner may not hand their coach / article / board member to
        # another team by changing its `team`
        new_team = request.data.get('team') if hasattr(request, 'data') else None
        if (new_team not in (None, '') and obj.__class__.__name__ != 'Team'
                and str(new_team) != str(getattr(team, 'pk', '')) and not is_admin(request.user)):
            from teams.models import Team
            return user_manages_team(request.user, Team.objects.filter(pk=new_team).first())
        # … nor move a media item into another team's (or a championship's)
        # album by changing its `album`
        new_album = request.data.get('album') if hasattr(request, 'data') else None
        if (new_album not in (None, '') and obj.__class__.__name__ == 'MediaItem'
                and str(new_album) != str(obj.album_id or '') and not is_admin(request.user)):
            from media_app.models import Album
            dest = Album.objects.filter(pk=new_album).first()
            return dest is not None and user_manages_team(request.user, dest.team)
        return True
