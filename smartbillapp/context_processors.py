def inject_username(request):
    authenticated_user = request.session.get('authenticated_user', None)
    return {'authenticated_user': authenticated_user}
